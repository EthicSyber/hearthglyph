"""Fighting-game frame data: moves made of frames, boxes that hit and get hit, and two fighters
stepped one frame at a time.

Everything counts in frames at 60 a second (:data:`FPS`), as fighting games do. A :class:`Move`
has ``startup`` frames before it can hit, ``active`` frames when its hit boxes are out, and
``recovery`` frames before you can act again. A hit puts the other fighter in *hitstun* for
``hitstun`` frames (``blockstun`` if they blocked), pushes them back, takes ``damage`` (``chip``
through a block) and freezes both for ``hitstop`` frames so the hit lands with weight. Whoever
can act first after it has the *advantage*: :meth:`Move.on_hit` and :meth:`Move.on_block`.

Positions are in pixels: ``x`` along the stage, ``y`` up from the floor. A :class:`Box` is given
facing right, from the fighter's feet, and turns round with them:

* hurt boxes: where a fighter can be hit (``stand_hurt``/``crouch_hurt`` on the
  :class:`Character`, or a move's own ``hurt``);
* hit boxes: a move's ``hit``, out during its active frames;
* the push box: what keeps two fighters from walking through each other.

Players press buttons and directions, not moves: an :class:`Intent` carries a ``button``, and
the fighter's :class:`Character` turns it into a move: a normal (``normals``, ``crouch_normals``),
a special from a motion (a :class:`Command` such as ``"236"`` + a button, a quarter circle
forward in numpad notation), a dash from a double tap, or a throw. Recent inputs are kept in an
:class:`InputLog`, so a button pressed a few frames early still comes out (the buffer), and a
move that connects can be cancelled into the moves it lists, which is how combos are made.
Launchers knock fighters into the air, where they can be juggled; throws can be broken.

    fight = Fight(Fighter(TRAINEE, 60), Fighter(TRAINEE, 140), width=200)
    fight.step(Intent(attack="jab"), Intent(dx=1))      # one frame: P1 jabs, P2 holds back
    for event in fight.events: ...                      # ("hit", Contact(...)), ("block", ...), ("ko", 1)

The same intents always make the same fight, so it can go back: :meth:`Fight.snapshot` keeps the
fight as it stands, :meth:`Fight.restore` puts it back, and :meth:`Fight.checksum` is a number two
computers can compare to see that they have the same one.
"""
from __future__ import annotations

import json
import zlib
from dataclasses import dataclass, field, replace
from operator import attrgetter
from pathlib import Path
from typing import Any, Mapping

from ..errors import CorruptSaveError, HearthValueError, StorageError
from .fightart import sample_art

FPS = 60
#: Holding back while an attack is coming from closer than this guards instead of walking away.
PROXIMITY = 90.0
#: Frames a knockdown keeps a fighter down (they can't be hit while down).
DOWN = 40
#: Frames a button press waits to come out (pressed a little early, during recovery).
BUFFER = 4
#: Frames back held to charge a charge move (``"[4]6"``).
CHARGE = 30
#: Frames the motion before a button may take (``"236"``: down, down-forward, forward).
WINDOW = 16
#: How much each hit of a combo does: the first two in full, then less and less.
SCALING = (1.0, 1.0, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3)
#: Hits a fighter can take in the air before falling out of reach.
JUGGLES = 4
#: Pixels a frame, a frame, pulling fighters in the air down.
GRAVITY = 0.6
#: Frames to press the throw button again and break a throw.
BREAK = 8
#: Numpad notation's arrows: 6 forward, 4 back, 2 down, 3 down-forward...
METER = 100
#: How a hit builds meter: the attacker gains its damage ÷ this (÷ twice this when blocked), and
#: the one hit gains damage ÷ twice this. Moves that cost meter build none.
METER_GAIN = 8
#: Sidestepping (a fight with ``lanes``): how many frames a step takes, pixels a frame into or
#: out of the screen, how far apart in depth a move that doesn't track misses, and how fast
#: fighters square up again (pixels a frame back towards the line).
SIDE_FRAMES = 12
SIDE_SPEED = 1.2
LANE = 8.0
SQUARE = 0.4
ARROWS = {1: "↙", 2: "↓", 3: "↘", 4: "←", 5: "·", 6: "→", 7: "↖", 8: "↑", 9: "↗"}
#: How an attack must be blocked: ``mid`` either way, ``low`` crouching, ``overhead`` standing,
#: ``unblockable`` not at all.
GUARDS = ("mid", "low", "overhead", "unblockable")


# ---------------------------------------------------------------------------------- boxes
@dataclass(frozen=True)
class Box:
    """A rectangle from a fighter's feet, facing right: ``x`` forward (negative behind), ``y`` up."""
    x: float
    y: float
    w: float
    h: float

    def __post_init__(self):
        if self.w <= 0 or self.h <= 0:
            raise HearthValueError(f"a box needs a size, not {self.w}×{self.h}", value=(self.w, self.h))

    def at(self, fx: float, fy: float, facing: int) -> tuple[float, float, float, float]:
        """Where it is on the stage for a fighter at ``(fx, fy)`` facing ``facing`` (1 right,
        -1 left): ``(left, bottom, right, top)``."""
        if facing >= 0:
            left = fx + self.x
        else:
            left = fx - self.x - self.w
        return left, fy + self.y, left + self.w, fy + self.y + self.h

    def to_data(self) -> list:
        """``[x, y, w, h]``, for a file."""
        return [self.x, self.y, self.w, self.h]

    @classmethod
    def from_data(cls, data: Any) -> "Box":
        """:raises CorruptSaveError: it isn't ``[x, y, w, h]``"""
        try:
            x, y, w, h = (float(v) for v in data)
        except (TypeError, ValueError) as e:
            raise CorruptSaveError(f"a box is [x, y, w, h], not {data!r}", cause=e) from e
        return cls(x, y, w, h)


def overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """Do two placed boxes (``(left, bottom, right, top)``) overlap? Touching edges don't."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# ---------------------------------------------------------------------------------- moves
@dataclass(frozen=True)
class Move:
    """One attack, frame by frame.

    :param startup: frames before the hit boxes come out (the first active frame is ``startup + 1``)
    :param active: frames the hit boxes are out
    :param recovery: frames after, before you can act
    :param damage: taken on a hit; ``chip`` through a block
    :param hitstun: frames the other fighter can't act after a hit; ``blockstun`` after a block
    :param pushback: pixels the other fighter slides back on a hit; ``block_push`` on a block
    :param hitstop: frames both freeze when it connects
    :param guard: how it must be blocked (:data:`GUARDS`)
    :param hit: its hit boxes (out on every active frame)
    :param hurt: hurt boxes while it's going on (the fighter's own, standing or crouching, if None)
    :param crouching: done crouching (a low, a sweep)
    :param knockdown: a hit puts them down
    :param advance: pixels a frame you move forward during startup and active (back if negative;
        a dash is a move with no hit boxes and an advance)
    :param launch: a hit throws them up at this speed (pixels a frame), to be juggled
    :param throw: a throw: it can't be blocked, only catches someone standing about, and can be
        broken by pressing throw within :data:`BREAK` frames
    :param invuln: its first frames with no hurt boxes at all (a reversal)
    :param cancels: moves it can be cancelled into once it has connected (``"specials"`` for
        every move that comes from a command)
    :param meter: meter it costs (a super: up to :data:`METER`); it can't be done without
    :param tracks: in a fight with lanes, it hits someone who has sidestepped (a sweeping
        swing); a move that doesn't track misses anyone more than :data:`LANE` out of line
    """
    name: str
    startup: int
    active: int
    recovery: int
    damage: int = 0
    chip: int = 0
    hitstun: int = 12
    blockstun: int = 8
    pushback: float = 6.0
    block_push: float = 8.0
    hitstop: int = 8
    guard: str = "mid"
    hit: tuple[Box, ...] = ()
    hurt: tuple[Box, ...] | None = None
    crouching: bool = False
    knockdown: bool = False
    advance: float = 0.0
    launch: float = 0.0
    throw: bool = False
    invuln: int = 0
    cancels: tuple[str, ...] = ()
    meter: int = 0
    tracks: bool = False

    def __post_init__(self):
        if not 0 <= self.meter <= METER:
            raise HearthValueError(f"{self.name}: meter is from 0 to {METER}", value=self.meter)
        if self.startup < 0 or self.active < 1 or self.recovery < 0:
            raise HearthValueError(f"{self.name}: startup and recovery from 0, active from 1",
                                   value=(self.startup, self.active, self.recovery))
        if self.guard not in GUARDS:
            raise HearthValueError(f"{self.name}: guard is one of {', '.join(GUARDS)}, not {self.guard!r}",
                                   value=self.guard)
        if not self.hit and (self.damage or self.throw):
            raise HearthValueError(f"{self.name}: a move that does damage needs a hit box")
        object.__setattr__(self, "hit", tuple(self.hit))
        object.__setattr__(self, "cancels", tuple(self.cancels))
        if self.hurt is not None:
            object.__setattr__(self, "hurt", tuple(self.hurt))

    @property
    def total(self) -> int:
        """Every frame of it."""
        return self.startup + self.active + self.recovery

    def phase(self, frame: int) -> str:
        """``"startup"``, ``"active"``, ``"recovery"`` or ``"done"`` for frame ``frame`` (from 1)."""
        if frame <= self.startup:
            return "startup"
        if frame <= self.startup + self.active:
            return "active"
        if frame <= self.total:
            return "recovery"
        return "done"

    def on_hit(self, frame: int | None = None) -> int:
        """Frames you're ahead after hitting with it on active frame ``frame`` (the first, unless
        given): their hitstun (or :data:`DOWN` for a knockdown, a throw or a launch, as if they
        landed at once) less what's left of your move."""
        return (DOWN if self.knockdown or self.throw or self.launch else self.hitstun) - self._left(frame)

    def on_block(self, frame: int | None = None) -> int:
        """Frames you're ahead (negative: behind) after it's blocked."""
        return self.blockstun - self._left(frame)

    def _left(self, frame: int | None) -> int:
        frame = self.startup + 1 if frame is None else frame
        return self.total - frame

    def to_data(self) -> dict:
        """The move as plain data (only what differs from the defaults), for a file."""
        data: dict[str, Any] = {"name": self.name, "startup": self.startup, "active": self.active,
                                "recovery": self.recovery}
        default = Move("x", 1, 1, 1, hit=(Box(0, 0, 1, 1),))
        for key in ("damage", "chip", "hitstun", "blockstun", "pushback", "block_push", "hitstop", "guard",
                    "crouching", "knockdown", "advance", "launch", "throw", "invuln", "meter", "tracks"):
            if getattr(self, key) != getattr(default, key):
                data[key] = getattr(self, key)
        if self.cancels:
            data["cancels"] = list(self.cancels)
        data["hit"] = [b.to_data() for b in self.hit]
        if self.hurt is not None:
            data["hurt"] = [b.to_data() for b in self.hurt]
        return data

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> "Move":
        """:raises CorruptSaveError: it isn't a move"""
        try:
            kw = dict(data)
            kw["hit"] = tuple(Box.from_data(b) for b in kw.get("hit", ()))
            if "hurt" in kw:
                kw["hurt"] = tuple(Box.from_data(b) for b in kw["hurt"])
            if "cancels" in kw:
                kw["cancels"] = tuple(str(c) for c in kw["cancels"])
            return cls(**kw)
        except (TypeError, HearthValueError) as e:
            raise CorruptSaveError(f"not a move: {e}", cause=e) from e


@dataclass(frozen=True)
class Command:
    """A move that comes from a motion: ``motion`` in numpad notation, read from the fighter's
    side (``6`` forward, ``4`` back, ``2`` down, ``3`` down-forward; ``"236"`` a quarter circle
    forward, ``"623"`` a dragon punch, ``"[4]6"`` back held :data:`CHARGE` frames then forward,
    ``"66"`` a double tap, ``"6"`` held forward), then ``button`` (None: the motion alone)."""
    motion: str
    button: str | None
    move: str

    def __post_init__(self):
        body = self.motion.replace("[", "").replace("]", "")
        if not body or any(c not in "123456789" for c in body):
            raise HearthValueError(f"a motion is numpad digits (\"236\", \"[4]6\"), not {self.motion!r}",
                                   value=self.motion)

    @property
    def label(self) -> str:
        """The motion in arrows, then the button: ``↓↘→ z``."""
        out, held = "", False
        for c in self.motion:
            if c == "[":
                held = True
            elif c == "]":
                held = False
            else:
                out += ARROWS[int(c)] + ("…" if held else "")
        return out + (f" {self.button}" if self.button else "")


@dataclass(frozen=True)
class Character:
    """A fighter's body and moves.

    :param walk: pixels a frame forward; ``back`` backward
    :param stand_hurt: hurt boxes standing; ``crouch_hurt`` crouching
    :param push: the push box
    :param normals: button → move, standing; ``crouch_normals`` crouching
    :param commands: moves from motions (:class:`Command`)
    :param throw_button: the button that throws (and breaks throws)
    :param art: its pictures (:class:`~hearthglyph.engine.fightart.Art`), or None for boxes
    """
    name: str
    moves: Mapping[str, Move]
    hp: int = 1000
    walk: float = 1.6
    back: float = 1.2
    stand_hurt: tuple[Box, ...] = (Box(-8, 0, 16, 44),)
    crouch_hurt: tuple[Box, ...] = (Box(-9, 0, 18, 28),)
    push: Box = Box(-6, 0, 12, 40)
    normals: Mapping[str, str] = field(default_factory=dict)
    crouch_normals: Mapping[str, str] = field(default_factory=dict)
    commands: tuple[Command, ...] = ()
    throw_button: str | None = None
    art: Any = None

    def __post_init__(self):
        object.__setattr__(self, "commands", tuple(self.commands))
        object.__setattr__(self, "stand_hurt", tuple(self.stand_hurt))
        object.__setattr__(self, "crouch_hurt", tuple(self.crouch_hurt))
        names = [*self.normals.values(), *self.crouch_normals.values(), *(c.move for c in self.commands)]
        for name in names:
            if name not in self.moves:
                raise HearthValueError(f"{self.name}: no move {name!r} for its buttons", value=name)

    @property
    def specials(self) -> set[str]:
        """The moves that come from commands (what ``cancels=("specials",)`` allows)."""
        return {c.move for c in self.commands}

    def to_data(self, compact: bool = False) -> dict:
        """The whole fighter as plain data: body, moves, buttons and pictures (``compact``:
        without the pictures that are drawn from poses, see :meth:`Art.to_data`)."""
        data: dict[str, Any] = {"name": self.name, "hp": self.hp, "walk": self.walk, "back": self.back,
                                "stand_hurt": [b.to_data() for b in self.stand_hurt],
                                "crouch_hurt": [b.to_data() for b in self.crouch_hurt],
                                "push": self.push.to_data(), "normals": dict(self.normals),
                                "crouch_normals": dict(self.crouch_normals),
                                "commands": [[c.motion, c.button, c.move] for c in self.commands],
                                "throw_button": self.throw_button,
                                "moves": [m.to_data() for m in self.moves.values()]}
        if self.art is not None:
            data["art"] = self.art.to_data(compact)
        return data

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> "Character":
        """:raises CorruptSaveError: it isn't a fighter"""
        from .fightart import Art
        try:
            moves = [Move.from_data(m) for m in data["moves"]]
            return cls(str(data["name"]), {m.name: m for m in moves}, hp=int(data.get("hp", 1000)),
                       walk=float(data.get("walk", 1.6)), back=float(data.get("back", 1.2)),
                       stand_hurt=tuple(Box.from_data(b) for b in data.get("stand_hurt", [[-8, 0, 16, 44]])),
                       crouch_hurt=tuple(Box.from_data(b) for b in data.get("crouch_hurt", [[-9, 0, 18, 28]])),
                       push=Box.from_data(data.get("push", [-6, 0, 12, 40])),
                       normals=dict(data.get("normals", {})), crouch_normals=dict(data.get("crouch_normals", {})),
                       commands=tuple(Command(str(m), b, str(n)) for m, b, n in data.get("commands", [])),
                       throw_button=data.get("throw_button"),
                       art=Art.from_data(data["art"]) if data.get("art") else None)
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a fighter: {e}", cause=e) from e

    def save(self, path: Any, compact: bool = False) -> Path:
        """Write it as JSON, safely (a crash leaves the old file); ``compact`` leaves out the
        pictures drawn from poses (drawn again when it's loaded).

        :raises StorageError: it can't be written
        """
        from ..term.store import atomic_write
        return atomic_write(path, json.dumps(self.to_data(compact), indent=1, ensure_ascii=False) + "\n")

    @classmethod
    def load(cls, path: Any) -> "Character":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a fighter"""
        path = Path(path)
        try:
            return cls.from_data(json.loads(path.read_text(encoding="utf-8")))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't a fighter", cause=e, path=str(path)) from e


# ------------------------------------------------------------------------------- fighters
#: What a :class:`Fighter`'s snapshot holds as it is, in order (then the move's name, and the inputs).
_KEPT = ("x", "y", "facing", "hp", "state", "frame", "stun", "connected", "crouching", "blocking", "combo", "slide",
         "hitstop", "vy", "juggle", "holding", "grabbed_at", "clock", "meter", "z", "aim", "side")
_kept = attrgetter(*_KEPT)


def _checksum(snapshot: tuple) -> int:
    return zlib.crc32(repr(snapshot).encode("utf-8"))


@dataclass
class Intent:
    """What a player wants this frame: ``dx`` along the stage (-1 left, 0, 1 right), crouching,
    a ``button`` pressed this frame (the character turns it into a move), an ``attack`` to
    start by name, or (in a fight with lanes) a ``side`` step: 1 into the screen, -1 out of it
    (down tapped twice also steps out)."""
    dx: int = 0
    crouch: bool = False
    attack: str | None = None
    button: str | None = None
    side: int = 0

    def held(self) -> "Intent":
        """What of it is likely still so next frame: the direction and the crouch, not the presses."""
        return Intent(self.dx, self.crouch)

    def to_data(self) -> list:
        """As a short list, the nothings at its end left out."""
        out = [self.dx, int(self.crouch), self.attack, self.button, self.side]
        while out and out[-1] in (0, None):
            out.pop()
        return out

    @classmethod
    def from_data(cls, data: Any) -> "Intent":
        """:raises HearthValueError: it isn't an intent"""
        if not isinstance(data, (list, tuple)) or len(data) > 5:
            raise HearthValueError("that isn't an intent")
        dx, crouch, attack, button, side = [*data, *(0, 0, None, None, 0)[len(data):]]
        if dx not in (-1, 0, 1) or side not in (-1, 0, 1) or crouch not in (0, 1) \
                or not all(x is None or isinstance(x, str) for x in (attack, button)):
            raise HearthValueError("that isn't an intent")
        return cls(int(dx), bool(crouch), attack, button, int(side))


def numpad(dx: int, crouch: bool, facing: int) -> int:
    """A direction in numpad notation from the fighter's side: 6 forward, 4 back, 2 down..."""
    ahead = 0 if dx == 0 else (1 if (dx > 0) == (facing > 0) else -1)
    return (2 if crouch else 5) + ahead


class InputLog:
    """The last couple of seconds of a fighter's inputs, frame by frame, for reading motions."""

    def __init__(self, keep: int = 120):
        self.keep = keep
        self.frames: list[list] = []                  # [frame, direction, button, used]

    def add(self, frame: int, direction: int, button: str | None) -> None:
        """One frame's direction (numpad) and the button pressed in it, if any."""
        self.frames.append([frame, direction, button, False])
        del self.frames[:-self.keep]

    def snapshot(self) -> tuple:
        """The inputs as they stand, for :meth:`restore`."""
        return tuple([tuple(f) for f in self.frames])

    def restore(self, saved: tuple) -> None:
        """Go back to a :meth:`snapshot`."""
        self.frames = [list(f) for f in saved]

    def press(self, now: int, buffer: int = BUFFER) -> tuple[int, str] | None:
        """The newest unused button press within ``buffer`` frames: ``(index, button)``."""
        for i in range(len(self.frames) - 1, -1, -1):
            frame, _, button, used = self.frames[i]
            if now - frame > buffer:
                break
            if button and not used:
                return i, button
        return None

    def use(self, index: int) -> None:
        """That press made a move: it won't make another."""
        self.frames[index][3] = True

    def direction(self, back: int = 0) -> int:
        """The direction ``back`` frames ago (5 when there's none)."""
        return self.frames[-1 - back][1] if back < len(self.frames) else 5

    def motion(self, motion: str, end: int, window: int = WINDOW) -> bool:
        """Was ``motion`` made in the frames up to index ``end``: its last direction at most
        :data:`BUFFER` frames before, each one before within ``window`` frames of where the next
        began (so a step can be held as long as you like)? A motion
        ending on a diagonal then forward or back (``"236"``) also counts from the diagonal
        (``"23"``), as fighting games are lenient there; a direction twice running (``"66"``) must
        be two presses, let go to neutral between (so the end of ``"236236"`` isn't a dash)."""
        if not self.frames or end < 0:
            return False
        if motion.startswith("["):
            held, _, rest = motion[1:].partition("]")
            return self._charge(int(held), rest, end)
        if self._steps([int(c) for c in motion], end, window):
            return True
        if len(motion) > 2 and motion[-1] in "46" and motion[-2] in "13":
            return self._steps([int(c) for c in motion[:-1]], end, window)
        return False

    def _steps(self, steps: list[int], end: int, window: int) -> bool:
        """Match ``steps`` backwards from ``end``. Each step may be held as long as you like:
        ``window`` is the most frames from the start of one step back to the one before it, so a
        slow down-forward still makes a dragon punch."""
        frames = self.frames
        now = frames[end][0]
        k, last, gap, i = len(steps) - 1, None, True, end

        def eases(d: int, step: int, after: int) -> bool:
            # a step in the middle that's straight down or up may be made on its diagonal, as the
            # next step is: forward, down-forward, down-forward still makes "623" (terminals that
            # don't say when a key goes up often never show the down alone)
            return step in (2, 8) and d == after and _near(d, step)
        while i >= 0:
            frame, d = frames[i][0], frames[i][1]
            if (now - frame > BUFFER) if last is None else (last - frame > window):
                return False
            between = 0 < k < len(steps) - 1 and eases(d, steps[k], steps[k + 1]) and i < end \
                and frames[i + 1][1] == d
            if gap and (d == steps[k] or between):
                j = i                                  # back over the rest of this step, held
                share = k > 0 and 0 < k - 1 < len(steps) - 1 and eases(d, steps[k - 1], steps[k])
                while j > 0 and frames[j - 1][1] == d and not (share and j - 1 <= i - 1 and j == i):
                    j -= 1
                last, i = frames[j][0], j - 1
                k -= 1
                if k < 0:
                    return True
                gap = steps[k] != steps[k + 1]          # the same again: not until it's been let go
                continue
            if k + 1 < len(steps) and d != steps[k + 1] and (d == 5 or steps[k] != steps[k + 1]):
                gap = True                             # (a double tap is let go to neutral between)
            i -= 1
        return False

    def _charge(self, held: int, rest: str, end: int) -> bool:
        """Back (or its diagonals) held :data:`CHARGE` frames, then ``rest`` soon after."""
        same = {held, held - 3, held + 3} if held in (4, 6) else {held, held - 1, held + 1}
        i = end
        while i >= 0 and self.frames[i][1] not in same:   # find the release, within the window
            if self.frames[end][0] - self.frames[i][0] > WINDOW:
                return False
            i -= 1
        if rest and not any(self.frames[k][1] == int(rest[-1]) for k in range(i + 1, end + 1)):
            return False
        count = 0
        while i >= 0 and self.frames[i][1] in same:
            count += 1
            i -= 1
        return count >= CHARGE


def _near(direction: int, target: int) -> bool:
    """Is ``direction`` the diagonal next to ``target`` (3 for 6 or 2...)?"""
    return direction in {6: (3, 9), 4: (1, 7), 2: (1, 3), 8: (7, 9)}.get(target, ())


class Fighter:
    """One fighter in a :class:`Fight`.

    ``state`` is ``"idle"``, ``"walk"``, ``"crouch"``, ``"attack"``, ``"hitstun"``,
    ``"blockstun"``, ``"air"`` (knocked up, falling), ``"grabbed"`` or ``"down"``; ``frame``
    counts frames in it from 1."""

    def __init__(self, character: Character, x: float, facing: int = 1):
        self.character = character
        self.x, self.y = float(x), 0.0
        self.facing = 1 if facing >= 0 else -1
        self.hp = character.hp
        self.state = "idle"
        self.frame = 0
        self.move: Move | None = None
        self.stun = 0
        self.connected = False                    # this move has hit or been blocked already
        self.crouching = False
        self.blocking = False                     # holding back this frame
        self.combo = 0                            # hits taken in a row without getting out of stun
        self.slide = 0.0                          # pushback still to slide, pixels a frame
        self.hitstop = 0
        self.vy = 0.0                             # rising (+) or falling, in the air
        self.juggle = 0                           # hits taken in the air since the launch
        self.holding = False                      # throwing the other one
        self.grabbed_at = 0                       # (when they were grabbed)
        self.clock = 0                            # frames since they appeared (for cycling pictures)
        self.meter = 0                            # up to METER, spent on supers
        self.z = 0.0                              # how far into the screen (a fight with lanes)
        self.aim = 0.0                            # where in depth their move is aimed
        self.side = 0                             # the way they're sidestepping
        self.inputs = InputLog()

    @property
    def actionable(self) -> bool:
        """Can they start something now?"""
        return self.state in ("idle", "walk", "crouch")

    @property
    def phase(self) -> str | None:
        """Their move's phase this frame, if they're attacking."""
        return self.move.phase(self.frame) if self.state == "attack" and self.move else None

    def hurtboxes(self) -> list[tuple[float, float, float, float]]:
        """Where they can be hit now (nowhere while down)."""
        if self.state in ("down", "grabbed") or (self.state == "air" and self.juggle >= JUGGLES):
            return []
        if self.state == "attack" and self.move is not None and self.frame <= self.move.invuln:
            return []
        if self.state == "attack" and self.move is not None and self.move.hurt is not None:
            boxes = self.move.hurt
        else:
            low = self.state != "air" and (self.crouching or (self.state == "attack" and self.move is not None
                                                              and self.move.crouching))
            boxes = self.character.crouch_hurt if low else self.character.stand_hurt
        return [b.at(self.x, self.y, self.facing) for b in boxes]

    def hitboxes(self) -> list[tuple[float, float, float, float]]:
        """Where their move hits now (only while it's active and hasn't connected)."""
        if self.phase != "active" or self.connected or self.move is None:
            return []
        return [b.at(self.x, self.y, self.facing) for b in self.move.hit]

    def pushbox(self) -> tuple[float, float, float, float]:
        """Where their push box is now."""
        return self.character.push.at(self.x, self.y, self.facing)

    def start(self, name: str) -> bool:
        """Start a move, if they can (or cancel into it: :meth:`can_cancel`)."""
        move = self.character.moves.get(name)
        if move is None:
            raise HearthValueError(f"{self.character.name} has no move {name!r}", value=name)
        if not (self.actionable or self.can_cancel(name)) or move.meter > self.meter:
            return False
        self.meter -= move.meter
        self.state, self.frame, self.move, self.connected, self.holding = "attack", 0, move, False, False
        return True

    def sprite(self) -> list[str] | None:
        """The picture to draw now (rows of palette letters, facing right), if they have art."""
        art = self.character.art
        if art is None:
            return None
        if self.state == "attack" and self.move is not None:
            m, f = self.move, self.frame
            phase = m.phase(f)
            start, length = {"startup": (1, m.startup), "active": (m.startup + 1, m.active),
                             "recovery": (m.startup + m.active + 1, m.recovery)}.get(phase, (1, 1))
            rows = art.pose_for("attack", f, m.name, phase, max(1, length), f - start + 1)
            if rows is not None:
                return rows
        state = self.state
        if state == "blockstun" and self.crouching:
            state = "crouch_blockstun"
        if state in ("idle", "walk") and self.blocking:
            state = "blockstun"
        return art.pose_for(state, self.clock)

    def snapshot(self) -> tuple:
        """Everything about them that changes in a fight, as plain values, for :meth:`restore`."""
        move, moves = self.move, self.character.moves
        name = None if move is None else move.name
        if move is not None and moves.get(name) is not move:      # listed under another name than its own
            name = next((k for k, m in moves.items() if m is move), name)
        return (*_kept(self), name, self.inputs.snapshot())

    def restore(self, saved: tuple) -> None:
        """Go back to a :meth:`snapshot` of this fighter (or of one with the same character).

        :raises HearthValueError: it isn't a fighter's snapshot, or it's in a move they don't have
        """
        if len(saved) != len(_KEPT) + 2:
            raise HearthValueError("that isn't a fighter's snapshot")
        *values, move, inputs = saved
        if move is not None and move not in self.character.moves:
            raise HearthValueError(f"{self.character.name} has no move {move!r}", value=move,
                                   hint="a snapshot only fits a fighter with the same character")
        for name, value in zip(_KEPT, values):
            setattr(self, name, value)
        self.move = None if move is None else self.character.moves[move]
        self.inputs.restore(inputs)

    def can_cancel(self, name: str) -> bool:
        """Could the move they're doing be cancelled into ``name`` now? (Only once it has
        connected, and only into what it lists.)"""
        m = self.move
        if self.state != "attack" or m is None or not self.connected or self.holding:
            return False
        return name in m.cancels or ("specials" in m.cancels and name in self.character.specials)

    def choose(self, now: int) -> tuple[str, int] | None:
        """The move their recent inputs ask for, and the input to use up: a command whose
        motion was made (longest first), else the button's normal (crouching or standing) or
        the throw."""
        press = self.inputs.press(now)
        ch = self.character
        if press is not None:
            index, button = press
            for c in sorted(ch.commands, key=lambda c: -len(c.motion)):
                if c.button == button and ch.moves[c.move].meter <= self.meter and self.inputs.motion(c.motion, index):
                    return c.move, index
            if button == ch.throw_button and "throw" in ch.moves:
                return "throw", index
            low = self.inputs.frames[index][1] in (1, 2, 3)
            name = (ch.crouch_normals if low else {}).get(button) or ch.normals.get(button)
            if name:
                return name, index
        last = len(self.inputs.frames) - 1
        for c in sorted(ch.commands, key=lambda c: -len(c.motion)):     # dashes: the motion alone
            if c.button is None and last >= 1 and self.inputs.direction() != self.inputs.direction(1) \
                    and self.inputs.motion(c.motion, last):
                return c.move, -1
        return None

    def _to(self, state: str) -> None:
        self.state, self.frame = state, 0


@dataclass
class Contact:
    """What happened when a move connected."""
    attacker: int                              # 0 or 1
    move: Move
    blocked: bool
    damage: int
    stun: int
    advantage: int
    combo: int


class Fight:
    """Two fighters on a stage ``width`` pixels wide, stepped a frame at a time.

    After each :meth:`step`, ``events`` holds what happened that frame: ``("hit", Contact)``,
    ``("block", Contact)``, ``("whiff", fighter index, move)`` when a move ends without connecting,
    ``("grab", fighter index)``, ``("throw", Contact)``, ``("tech", fighter index)`` for a broken
    throw, ``("super", fighter index)`` when a move that costs meter starts, ``("side", fighter
    index)`` when someone sidesteps, and ``("ko", loser index)``.

    With ``lanes``, fighters can sidestep (``Intent(side=...)``, or down tapped twice): each has
    a depth ``z``, a move is aimed where the other one was as it started, and one that doesn't
    track misses if they're more than :data:`LANE` out of line by then. Fighters not attacking
    square up again a little each frame."""

    def __init__(self, a: Fighter, b: Fighter, width: float = 320.0, lanes: bool = False):
        if width <= 0:
            raise HearthValueError("a stage needs a width", value=width)
        self.fighters = [a, b]
        self.width = float(width)
        self.lanes = lanes
        self.frame = 0
        self.tick = 0                                 # frames that moved (not frozen by hit-stop)
        self.events: list[tuple] = []
        self.hitstop = 0
        self._face()

    def _face(self) -> None:
        a, b = self.fighters
        if a.x != b.x:
            if a.actionable:
                a.facing = 1 if b.x > a.x else -1
            if b.actionable:
                b.facing = 1 if a.x > b.x else -1

    def step(self, *intents: Intent) -> list[tuple]:
        """One frame, with each fighter's :class:`Intent` (nothing for those not given)."""
        intents = tuple(intents) + (Intent(),) * (2 - len(intents))
        self.events = []
        self.frame += 1
        if self.hitstop > 0:                        # the hit lands: everything holds still, but what's
            self.hitstop -= 1                       # pressed now still counts (a combo's next move)
            for f, want in zip(self.fighters, intents):
                f.inputs.add(self.tick, numpad(want.dx, want.crouch, f.facing), want.button)
            return self.events
        self.tick += 1
        for i, (f, want) in enumerate(zip(self.fighters, intents)):
            self._act(f, want, self.fighters[1 - i])
            if f.state == "attack" and f.frame == 0:      # aimed where the other one is now
                f.aim = self.fighters[1 - i].z
        for i, f in enumerate(self.fighters):
            self._advance(i, f)
            if f.state not in ("side", "attack") and f.z:      # squaring up again
                f.z = 0.0 if abs(f.z) <= SQUARE else f.z - SQUARE * (1 if f.z > 0 else -1)
        self._push()
        self._face()
        self._hits()
        return self.events

    # ----------------------------------------------------------------- going back
    def snapshot(self) -> tuple:
        """The fight as it stands, as plain values nothing changes later, for :meth:`restore`. (Not
        its ``events``: those belong to the step that made them.)"""
        a, b = self.fighters
        return self.frame, self.tick, self.hitstop, a.snapshot(), b.snapshot()

    def restore(self, saved: tuple) -> None:
        """Go back (or forward) to a :meth:`snapshot`: the same intents from there play out exactly
        the same. ``events`` is empty until the next step.

        :raises HearthValueError: it isn't a fight's snapshot, or its fighters are others
        """
        if len(saved) != 5:
            raise HearthValueError("that isn't a fight's snapshot")
        frame, tick, hitstop, *each = saved
        before = [f.snapshot() for f in self.fighters]
        try:
            for f, one in zip(self.fighters, each):
                f.restore(one)
        except HearthValueError:                      # leave the fight as it was
            for f, one in zip(self.fighters, before):
                f.restore(one)
            raise
        self.frame, self.tick, self.hitstop = frame, tick, hitstop
        self.events = []

    def checksum(self) -> int:
        """A number for the fight as it stands: two that differ have different ones (all but
        certainly), the same on every computer."""
        return _checksum(self.snapshot())

    # ----------------------------------------------------------------- each fighter
    def _act(self, f: Fighter, want: Intent, other: Fighter) -> None:
        back = want.dx != 0 and (want.dx > 0) != (f.facing > 0)
        f.blocking = back and f.state in ("idle", "walk", "crouch", "blockstun")
        f.inputs.add(self.tick, numpad(want.dx, want.crouch, f.facing), want.button)
        if f.state == "blockstun":
            f.crouching = want.crouch                 # can switch between high and low guard
        if f.state == "grabbed":
            press = f.inputs.press(self.tick, buffer=self.tick - f.grabbed_at + 2)   # (a hair early counts)
            if press is not None and press[1] == f.character.throw_button:
                f.inputs.use(press[0])
                self._tech(f, other)
            return
        if self.lanes and f.actionable:
            frames = f.inputs.frames
            twice = len(frames) > 1 and frames[-1][1] == 2 and frames[-2][1] != 2 \
                and f.inputs.motion("22", len(frames) - 1)
            side = want.side or (-1 if twice else 0)
            if side:
                f.side, f.crouching = (1 if side > 0 else -1), False
                f._to("side")
                self.events.append(("side", self.fighters.index(f)))
                return
        if want.attack and (f.actionable or f.can_cancel(want.attack)):
            if f.start(want.attack) and f.move.meter:
                self.events.append(("super", self.fighters.index(f)))
            return
        if f.actionable or f.state == "attack":
            chosen = f.choose(self.tick)
            if chosen is not None and f.start(chosen[0]):
                if chosen[1] >= 0:
                    f.inputs.use(chosen[1])
                f.crouching = want.crouch
                if f.move.meter:
                    self.events.append(("super", self.fighters.index(f)))
                return
        if f.actionable:
            f.crouching = want.crouch
            if want.crouch:
                if f.state != "crouch":
                    f._to("crouch")
            elif want.dx and back and other.state == "attack" and abs(other.x - f.x) < PROXIMITY:
                if f.state != "idle":                 # an attack's coming: hold your ground and guard
                    f._to("idle")
            elif want.dx:
                speed = f.character.back if back else f.character.walk
                f.x += want.dx * speed
                if f.state != "walk":
                    f._to("walk")
            elif f.state != "idle":
                f._to("idle")

    def _advance(self, i: int, f: Fighter) -> None:
        f.frame += 1
        f.clock += 1
        if f.slide:
            f.x += f.slide
            f.slide *= 0.7
            if abs(f.slide) < 0.2:
                f.slide = 0.0
        if f.state == "attack" and f.move is not None:
            if f.move.advance and f.phase in ("startup", "active"):
                f.x += f.move.advance * f.facing
            if f.frame > f.move.total:
                if not f.connected:
                    self.events.append(("whiff", i, f.move))
                f.move = None
                f._to("crouch" if f.crouching else "idle")
        elif f.state in ("hitstun", "blockstun"):
            if f.frame > f.stun:
                f.combo = 0
                f._to("crouch" if f.crouching else "idle")
        elif f.state == "down":
            if f.frame > f.stun:
                f.combo = f.juggle = 0
                f._to("idle")
        elif f.state == "air":
            f.y += f.vy
            f.vy -= GRAVITY
            if f.y <= 0:
                f.y, f.vy = 0.0, 0.0
                f.stun = DOWN
                f._to("down")
        elif f.state == "side":
            f.z += f.side * SIDE_SPEED
            if f.frame >= SIDE_FRAMES:
                f._to("idle")
        elif f.state == "grabbed" and f.frame > BREAK:
            self._thrown(1 - i)

    def _push(self) -> None:
        a, b = self.fighters
        for f in (a, b):
            half = f.character.push.w / 2
            f.x = min(max(f.x, half), self.width - half)
        pa, pb = a.pushbox(), b.pushbox()
        if overlap(pa, pb):
            depth = min(pa[2], pb[2]) - max(pa[0], pb[0])
            left, right = (a, b) if a.x <= b.x else (b, a)
            left.x -= depth / 2
            right.x += depth / 2
            for f in (a, b):                          # against a wall, the other one moves
                half = f.character.push.w / 2
                if f.x < half:
                    other = b if f is a else a
                    other.x += half - f.x
                    f.x = half
                elif f.x > self.width - half:
                    other = b if f is a else a
                    other.x -= f.x - (self.width - half)
                    f.x = self.width - half

    def _hits(self) -> None:
        landed = []
        for i, f in enumerate(self.fighters):
            other = self.fighters[1 - i]
            boxes = f.hitboxes()
            if f.move is not None and f.move.throw and other.state not in ("idle", "walk", "crouch", "attack"):
                continue                              # nothing to grab: in stun, down or in the air
            if f.move is not None and f.move.throw and other.state == "attack" and other.phase != "startup":
                continue
            if boxes and self.lanes and not f.move.tracks and abs(other.z - f.aim) > LANE:
                continue                              # they stepped out of its way
            if boxes and any(overlap(h, u) for h in boxes for u in other.hurtboxes()):
                landed.append((i, f.move, f.frame))
        for i, move, frame in landed:                 # both at once: a trade
            self._land(i, move, frame)
        if landed:
            self.hitstop = max(move.hitstop for _, move, _ in landed)
            for i, f in enumerate(self.fighters):
                if f.hp <= 0 and not any(e[0] == "ko" for e in self.events):
                    self.events.append(("ko", i))

    def _land(self, i: int, move: Move, frame: int) -> None:
        f, other = self.fighters[i], self.fighters[1 - i]
        f.connected = True
        if move.throw and other.state == "attack" and other.move is not None and other.move.throw:
            other.holding = False                     # throwing too, at the same moment: broken
            self._tech(other, f)
            return
        if move.throw:                                # caught: they have a moment to break it
            f.holding = True
            other.move, other.crouching = None, False
            other._to("grabbed")
            other.grabbed_at = self.tick
            self.events.append(("grab", i))
            return
        blocked = other.blocking and other.state not in ("down", "air") and self.can_block(other, move)
        if blocked:
            other.hp = max(0, other.hp - move.chip)
            other.stun = move.blockstun
            other._to("blockstun")
            push = move.block_push
        else:
            if other.state in ("hitstun", "air"):
                other.combo += 1
            else:
                other.combo = 1
            damage = round(move.damage * SCALING[min(other.combo, len(SCALING)) - 1])
            other.hp = max(0, other.hp - damage)
            if move.launch or other.state == "air":   # up they go (again)
                other.vy = move.launch if move.launch else max(other.vy, 3.0)
                other.juggle += 1
                other.crouching = False
                if other.state != "air":
                    other._to("air")
                other.stun = 0
            elif move.knockdown or other.hp <= 0:
                other.stun = DOWN
                other._to("down")
                other.crouching = False
            else:
                other.stun = move.hitstun
                other._to("hitstun")
            other.move = None
            push = move.pushback
        # pushed back; against the wall, the attacker slides back instead
        half = other.character.push.w / 2
        room = (self.width - half - other.x) if f.facing > 0 else (other.x - half)
        mine = max(0.0, push - room)
        other.slide = f.facing * min(push, room) * 0.3
        f.slide = -f.facing * mine * 0.3
        if not move.meter:                            # meter, for both
            gain = move.chip if blocked else damage
            f.meter = min(METER, f.meter + gain // (METER_GAIN * (2 if blocked else 1)))
            other.meter = min(METER, other.meter + gain // (METER_GAIN * 2))
        stun = other.stun
        adv = stun - (move.total - frame)
        details = Contact(i, move, blocked, move.chip if blocked else damage, stun, adv, other.combo)
        self.events.append(("block" if blocked else "hit", details))

    def _thrown(self, i: int) -> None:
        """The throw goes through."""
        f, other = self.fighters[i], self.fighters[1 - i]
        move = f.move
        f.holding = False
        if move is None:
            return
        other.hp = max(0, other.hp - move.damage)
        other.combo = 1
        other.stun = DOWN
        other._to("down")
        other.x = f.x - f.facing * 20                 # thrown over to the other side
        other.facing = -other.facing
        other.slide = -f.facing * move.pushback * 0.3
        self.events.append(("throw", Contact(i, move, False, move.damage, DOWN, DOWN - (move.total - f.frame), 1)))
        if other.hp <= 0:
            self.events.append(("ko", 1 - i))

    def _tech(self, f: Fighter, other: Fighter) -> None:
        """A throw broken: both pushed apart, even."""
        other.holding, other.move = False, None
        for who in (f, other):
            who.stun = 12
            who._to("blockstun")
            who.slide = -who.facing * 4.0
        self.events.append(("tech", self.fighters.index(f)))

    @staticmethod
    def can_block(f: Fighter, move: Move) -> bool:
        """Would ``f``'s guard (standing or crouching) stop ``move``?"""
        if move.guard == "unblockable":
            return False
        if move.guard == "low":
            return f.crouching
        if move.guard == "overhead":
            return not f.crouching
        return True

    @property
    def over(self) -> bool:
        """Has someone been knocked out?"""
        return any(f.hp <= 0 for f in self.fighters)


# ------------------------------------------------------------------------------ a sample
def _moves(*moves: Move) -> dict[str, Move]:
    return {m.name: m for m in moves}


#: A sample fighter to try moves on. Buttons: ``z`` jab, ``x`` kick (crouching: a low sweep),
#: ``c`` heavy (with forward: an overhead), ``v`` throw. Specials: ``236 z`` Ember Rush, ``623 x``
#: Rising Ember (a launcher, untouchable as it starts), ``[4]6 c`` Coal Charge; ``66`` and ``44``
#: dash; with a full meter, ``236236 c`` Inferno. The sweep, the heavy and Inferno track (they
#: catch someone sidestepping). The jab cancels into the kick and specials, the kick and heavy into specials.
TRAINEE = Character("Trainee", _moves(
    Move("jab", 4, 2, 7, damage=30, chip=0, hitstun=12, blockstun=9, hitstop=6, pushback=4,
         hit=(Box(6, 30, 20, 8),), cancels=("jab", "kick", "specials")),
    Move("kick", 8, 3, 14, damage=60, chip=5, hitstun=17, blockstun=12, hitstop=9, pushback=7,
         hit=(Box(6, 16, 26, 10),), cancels=("specials",)),
    Move("sweep", 9, 3, 20, damage=70, chip=6, guard="low", crouching=True, knockdown=True, blockstun=11,
         hitstop=9, tracks=True, hit=(Box(4, 0, 30, 8),)),
    Move("overhead", 18, 2, 16, damage=60, chip=5, guard="overhead", hitstun=16, blockstun=10, hitstop=10,
         advance=0.6, hit=(Box(4, 26, 22, 18),)),
    Move("heavy", 14, 4, 24, damage=110, chip=10, hitstun=21, blockstun=14, hitstop=12, pushback=10,
         block_push=12, advance=0.4, tracks=True, hit=(Box(6, 22, 30, 14),), cancels=("specials",)),
    Move("rush", 10, 4, 18, damage=90, chip=12, hitstun=18, blockstun=12, hitstop=10, pushback=12, block_push=14,
         advance=2.2, hit=(Box(4, 14, 24, 22),)),
    Move("rising", 3, 6, 10, damage=100, chip=10, blockstun=10, hitstop=12, launch=7.0, invuln=5, pushback=2,
         hit=(Box(-2, 18, 30, 36),)),
    Move("charge", 12, 6, 16, damage=95, chip=12, hitstun=20, blockstun=13, hitstop=11, pushback=14,
         advance=3.2, hit=(Box(2, 8, 24, 28),)),
    Move("throw", 5, 2, 25, damage=120, throw=True, guard="unblockable", hitstop=6, pushback=18,
         hit=(Box(4, 10, 20, 30),)),
    Move("dash", 0, 14, 4, advance=3.0),
    Move("backdash", 0, 16, 6, advance=-2.6, invuln=6),
    Move("inferno", 6, 10, 30, damage=260, chip=40, meter=METER, knockdown=True, invuln=8, hitstop=16,
         pushback=16, block_push=18, blockstun=16, advance=2.6, tracks=True, hit=(Box(0, 4, 36, 42),)),
), normals={"z": "jab", "x": "kick", "c": "heavy"}, crouch_normals={"x": "sweep"},
    commands=(Command("236", "z", "rush"), Command("623", "x", "rising"), Command("[4]6", "c", "charge"),
              Command("236236", "c", "inferno"), Command("6", "c", "overhead"), Command("66", None, "dash"), Command("44", None, "backdash")),
    throw_button="v", art=sample_art())


def with_moves(character: Character, **moves: Move) -> Character:
    """A copy of a character with moves added or changed."""
    return replace(character, moves={**character.moves, **moves})


def frame_bar(move: Move) -> str:
    """The move as a strip of letters: ``s`` startup, ``A`` active, ``r`` recovery."""
    return "s" * move.startup + "A" * move.active + "r" * move.recovery


__all__ = ["Box", "Character", "ARROWS", "BREAK", "BUFFER", "CHARGE", "Command", "Contact", "DOWN", "FPS", "GRAVITY", "InputLog", "JUGGLES", "LANE", "METER", "METER_GAIN", "SIDE_FRAMES", "SIDE_SPEED", "SQUARE",
           "PROXIMITY", "SCALING", "WINDOW", "numpad", "Fight", "Fighter", "GUARDS", "Intent", "Move", "TRAINEE",
           "frame_bar", "overlap", "with_moves"]
