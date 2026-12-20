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

    fight = Fight(Fighter(TRAINEE, 60), Fighter(TRAINEE, 140), width=200)
    fight.step(Intent(attack="jab"), Intent(dx=1))      # one frame: P1 jabs, P2 holds back
    for event in fight.events: ...                      # ("hit", Contact(...)), ("block", ...), ("ko", 1)
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping

from ..errors import CorruptSaveError, HearthValueError

FPS = 60
#: Holding back while an attack is coming from closer than this guards instead of walking away.
PROXIMITY = 90.0
#: Frames a knockdown keeps a fighter down (they can't be hit while down).
DOWN = 40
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
    :param advance: pixels a frame you move forward during startup and active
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

    def __post_init__(self):
        if self.startup < 0 or self.active < 1 or self.recovery < 0:
            raise HearthValueError(f"{self.name}: startup and recovery from 0, active from 1",
                                   value=(self.startup, self.active, self.recovery))
        if self.guard not in GUARDS:
            raise HearthValueError(f"{self.name}: guard is one of {', '.join(GUARDS)}, not {self.guard!r}",
                                   value=self.guard)
        if not self.hit:
            raise HearthValueError(f"{self.name}: a move needs a hit box")
        object.__setattr__(self, "hit", tuple(self.hit))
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
        given): their hitstun (or :data:`DOWN` for a knockdown) less what's left of your move."""
        return (DOWN if self.knockdown else self.hitstun) - self._left(frame)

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
                    "crouching", "knockdown", "advance"):
            if getattr(self, key) != getattr(default, key):
                data[key] = getattr(self, key)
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
            return cls(**kw)
        except (TypeError, HearthValueError) as e:
            raise CorruptSaveError(f"not a move: {e}", cause=e) from e


@dataclass(frozen=True)
class Character:
    """A fighter's body and moves.

    :param walk: pixels a frame forward; ``back`` backward
    :param stand_hurt: hurt boxes standing; ``crouch_hurt`` crouching
    :param push: the push box
    """
    name: str
    moves: Mapping[str, Move]
    hp: int = 1000
    walk: float = 1.6
    back: float = 1.2
    stand_hurt: tuple[Box, ...] = (Box(-8, 0, 16, 44),)
    crouch_hurt: tuple[Box, ...] = (Box(-9, 0, 18, 28),)
    push: Box = Box(-6, 0, 12, 40)


# ------------------------------------------------------------------------------- fighters
@dataclass
class Intent:
    """What a player wants this frame: ``dx`` along the stage (-1 left, 0, 1 right), crouching,
    and an attack to start (by name)."""
    dx: int = 0
    crouch: bool = False
    attack: str | None = None


class Fighter:
    """One fighter in a :class:`Fight`.

    ``state`` is ``"idle"``, ``"walk"``, ``"crouch"``, ``"attack"``, ``"hitstun"``,
    ``"blockstun"`` or ``"down"``; ``frame`` counts frames in it from 1."""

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
        if self.state == "down":
            return []
        if self.state == "attack" and self.move is not None and self.move.hurt is not None:
            boxes = self.move.hurt
        else:
            low = self.crouching or (self.state == "attack" and self.move is not None and self.move.crouching)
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
        """Start a move, if they can."""
        move = self.character.moves.get(name)
        if move is None:
            raise HearthValueError(f"{self.character.name} has no move {name!r}", value=name)
        if not self.actionable:
            return False
        self.state, self.frame, self.move, self.connected = "attack", 0, move, False
        return True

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
    and ``("ko", loser index)``."""

    def __init__(self, a: Fighter, b: Fighter, width: float = 320.0):
        if width <= 0:
            raise HearthValueError("a stage needs a width", value=width)
        self.fighters = [a, b]
        self.width = float(width)
        self.frame = 0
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
        if self.hitstop > 0:                        # the hit lands: everything holds still
            self.hitstop -= 1
            return self.events
        for i, (f, want) in enumerate(zip(self.fighters, intents)):
            self._act(f, want, self.fighters[1 - i])
        for i, f in enumerate(self.fighters):
            self._advance(i, f)
        self._push()
        self._face()
        self._hits()
        return self.events

    # ----------------------------------------------------------------- each fighter
    def _act(self, f: Fighter, want: Intent, other: Fighter) -> None:
        back = want.dx != 0 and (want.dx > 0) != (f.facing > 0)
        f.blocking = back and f.state in ("idle", "walk", "crouch", "blockstun")
        if f.state == "blockstun":
            f.crouching = want.crouch                 # can switch between high and low guard
        if want.attack and f.actionable:
            f.start(want.attack)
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
                f.combo = 0
                f._to("idle")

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
        blocked = other.blocking and other.state != "down" and self.can_block(other, move)
        if blocked:
            other.hp = max(0, other.hp - move.chip)
            other.stun = move.blockstun
            other._to("blockstun")
            push = move.block_push
        else:
            if other.state in ("hitstun",):
                other.combo += 1
            else:
                other.combo = 1
            other.hp = max(0, other.hp - move.damage)
            if move.knockdown or other.hp <= 0:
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
        stun = other.stun
        adv = stun - (move.total - frame)
        details = Contact(i, move, blocked, move.chip if blocked else move.damage, stun, adv, other.combo)
        self.events.append(("block" if blocked else "hit", details))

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


#: A sample fighter to try moves on: quick jab, a mid kick, a low sweep, an overhead and a heavy.
TRAINEE = Character("Trainee", _moves(
    Move("jab", 4, 2, 7, damage=30, chip=0, hitstun=12, blockstun=9, hitstop=6, pushback=4,
         hit=(Box(6, 30, 20, 8),)),
    Move("kick", 8, 3, 14, damage=60, chip=5, hitstun=17, blockstun=12, hitstop=9, pushback=7,
         hit=(Box(6, 16, 26, 10),)),
    Move("sweep", 9, 3, 20, damage=70, chip=6, guard="low", crouching=True, knockdown=True, blockstun=11,
         hitstop=9, hit=(Box(4, 0, 30, 8),)),
    Move("overhead", 18, 2, 16, damage=60, chip=5, guard="overhead", hitstun=16, blockstun=10, hitstop=10,
         advance=0.6, hit=(Box(4, 26, 22, 18),)),
    Move("heavy", 14, 4, 24, damage=110, chip=10, hitstun=21, blockstun=14, hitstop=12, pushback=10,
         block_push=12, advance=0.4, hit=(Box(6, 22, 30, 14),)),
))


def with_moves(character: Character, **moves: Move) -> Character:
    """A copy of a character with moves added or changed."""
    return replace(character, moves={**character.moves, **moves})


def frame_bar(move: Move) -> str:
    """The move as a strip of letters: ``s`` startup, ``A`` active, ``r`` recovery."""
    return "s" * move.startup + "A" * move.active + "r" * move.recovery


__all__ = ["Box", "Character", "Contact", "DOWN", "FPS", "PROXIMITY", "Fight", "Fighter", "GUARDS", "Intent", "Move", "TRAINEE",
           "frame_bar", "overlap", "with_moves"]
