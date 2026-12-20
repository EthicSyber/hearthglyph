"""Fighters' pictures: a jointed figure posed by angles and drawn as pixel art.

Drawing a fighter's every frame by hand is a lot of work, so a pose here is a handful of angles
(how far the torso leans, where each arm and leg points) and :func:`draw_pose` draws the figure
from them: rows of palette letters, the size of the fighter's boxes (one pixel a stage pixel),
feet at the bottom middle, facing right. Change the :class:`Look` for other colours or build;
the rows can be saved and edited in the sprite editor like any other sprite.

Angles are in degrees from straight down for limbs (positive is forward), and from straight up
for the torso and head (positive leans forward).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Mapping

WIDTH, HEIGHT = 48, 64                 # every pose's rows: feet at the bottom middle


@dataclass(frozen=True)
class Look:
    """A fighter's colours and build: limb lengths in pixels, and palette colours for skin,
    clothes (and their shade, on the limbs behind), the belt and hair."""
    skin: str = "#e0b088"
    skin_shade: str = "#a87858"
    gi: str = "#e8e0d0"
    gi_shade: str = "#a8a090"
    belt: str = "#c03a2a"
    hair: str = "#3a2a20"
    thigh: float = 12.0
    shin: float = 12.0
    torso: float = 15.0
    upper_arm: float = 9.0
    forearm: float = 9.0
    head: float = 4.2

    @property
    def palette(self) -> dict[str, str]:
        """Its colours by the letters :func:`draw_pose` uses."""
        return {letter: getattr(self, name) for letter, name in LETTERS.items()}


#: Which palette letter is which of a :class:`Look`'s colours.
LETTERS = {"a": "skin", "f": "skin_shade", "b": "gi", "c": "gi_shade", "d": "belt", "e": "hair"}
#: A :class:`Look`'s build: its limb lengths, in pixels.
BUILD = ("thigh", "shin", "torso", "upper_arm", "forearm", "head")


def _known(cls, data: Mapping[str, Any]) -> dict[str, Any]:
    """The keys of ``data`` that are fields of the dataclass ``cls`` (others are ignored)."""
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


@dataclass(frozen=True)
class Pose:
    """A pose: angles for each joint, and how low the hips sit (``crouch``, pixels) or how far
    off the floor the whole figure is (``lift``)."""
    lean: float = 5.0
    head: float = 0.0
    f_arm: float = 40.0
    f_fore: float = 120.0
    b_arm: float = 20.0
    b_fore: float = 110.0
    f_thigh: float = 18.0
    f_shin: float = -4.0
    b_thigh: float = -18.0
    b_shin: float = -20.0
    crouch: float = 0.0
    lift: float = 0.0


def _at(x: float, y: float, angle: float, length: float, up: bool = False) -> tuple[float, float]:
    """The end of a limb from (x, y) at ``angle`` (from down, or from up)."""
    a = math.radians(angle)
    if up:
        return x + math.sin(a) * length, y + math.cos(a) * length
    return x + math.sin(a) * length, y - math.cos(a) * length


def draw_pose(pose: Pose, look: Look = Look()) -> list[str]:
    """The figure in ``pose`` as rows of palette letters (``.`` see-through), :data:`WIDTH` ×
    :data:`HEIGHT`, feet at the bottom middle, facing right."""
    grid = [["."] * WIDTH for _ in range(HEIGHT)]
    hip = (0.0, look.thigh + look.shin - pose.crouch)

    def legs():
        out = []
        for thigh, shin in ((pose.f_thigh, pose.f_shin), (pose.b_thigh, pose.b_shin)):
            knee = _at(*hip, thigh, look.thigh)
            foot = _at(*knee, shin, look.shin)
            out.append((knee, foot))
        return out
    lowest = min(foot[1] for _, foot in legs())
    lift = pose.lift - lowest                          # the lower foot on the floor (or lifted)
    hip = (hip[0], hip[1] + lift)
    neck = _at(*hip, pose.lean, look.torso, up=True)
    shoulder = _at(*hip, pose.lean, look.torso - 2, up=True)
    head = _at(*neck, pose.lean + pose.head, look.head + 1, up=True)

    def px(x: float, y: float) -> tuple[int, int]:
        return int(round(WIDTH / 2 + x)), int(round(HEIGHT - 1 - y))

    def dot(x: float, y: float, ch: str, r: float) -> None:
        cx, cy = px(x, y)
        n = int(math.ceil(r))
        for dy in range(-n, n + 1):
            for dx in range(-n, n + 1):
                if dx * dx + dy * dy <= r * r + 0.25 and 0 <= cy + dy < HEIGHT and 0 <= cx + dx < WIDTH:
                    grid[cy + dy][cx + dx] = ch

    def limb(a: tuple[float, float], b: tuple[float, float], ch: str, r: float) -> None:
        steps = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) * 2))
        for i in range(steps + 1):
            t = i / steps
            dot(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, ch, r)

    (fk, ff), (bk, bf) = legs()                      # (from the hips where they are now)
    b_elbow = _at(*shoulder, pose.b_arm, look.upper_arm)
    b_hand = _at(*b_elbow, pose.b_fore, look.forearm)
    limb(shoulder, b_elbow, "c", 1.4)                # the arm behind, in shade
    limb(b_elbow, b_hand, "f", 1.1)
    dot(*b_hand, "f", 1.6)
    limb(hip, bk, "c", 1.9)                          # the leg behind
    limb(bk, bf, "c", 1.6)
    dot(bf[0] + 1, bf[1], "f", 1.0)
    limb(hip, fk, "b", 1.9)                          # the leg in front
    limb(fk, ff, "b", 1.6)
    dot(ff[0] + 1, ff[1], "a", 1.0)
    limb(hip, shoulder, "b", 3.2)                    # the body
    bx, by = _at(*hip, pose.lean, 1.5, up=True)      # the belt, across the body
    a = math.radians(pose.lean)
    limb((bx - math.cos(a) * 2.6, by + math.sin(a) * 2.6), (bx + math.cos(a) * 2.6, by - math.sin(a) * 2.6), "d", 0.8)
    dot(*head, "a", look.head)
    hx, hy = _at(*head, pose.lean + pose.head - 50, look.head * 0.6, up=True)
    dot(hx, hy, "e", look.head * 0.75)               # hair, on the back of the head
    f_elbow = _at(*shoulder, pose.f_arm, look.upper_arm)
    f_hand = _at(*f_elbow, pose.f_fore, look.forearm)
    limb(shoulder, f_elbow, "b", 1.5)                # the arm in front
    limb(f_elbow, f_hand, "a", 1.2)
    dot(*f_hand, "a", 1.8)
    return ["".join(r) for r in grid]


#: The sample fighter's poses.
POSES: dict[str, Pose] = {
    "idle": Pose(),
    "idle2": Pose(lean=7, crouch=1, f_arm=45, b_arm=25),
    "walk": Pose(f_thigh=28, f_shin=8, b_thigh=-22, b_shin=-30, f_arm=30, b_arm=35),
    "walk2": Pose(f_thigh=6, f_shin=-14, b_thigh=-6, b_shin=-6, f_arm=50, b_arm=10),
    "crouch": Pose(lean=20, crouch=12, f_thigh=70, f_shin=-30, b_thigh=40, b_shin=-60, f_arm=50, b_arm=30),
    "block": Pose(lean=-6, f_arm=75, f_fore=168, b_arm=55, b_fore=160),
    "crouch_block": Pose(lean=15, crouch=12, f_thigh=70, f_shin=-30, b_thigh=40, b_shin=-60, f_arm=80, f_fore=170,
                         b_arm=60, b_fore=165),
    "jab_ready": Pose(lean=8, f_arm=60, f_fore=100),
    "jab": Pose(lean=12, f_arm=95, f_fore=95, b_arm=10),
    "kick_ready": Pose(lean=-5, f_thigh=70, f_shin=-30, b_thigh=-5, b_shin=-5),
    "kick": Pose(lean=-15, f_thigh=95, f_shin=95, b_thigh=-10, b_shin=-10, f_arm=60, b_arm=-30),
    "sweep": Pose(lean=30, crouch=14, f_thigh=95, f_shin=92, b_thigh=50, b_shin=-60, f_arm=80, b_arm=40),
    "overhead_up": Pose(lean=-12, f_arm=175, f_fore=160, b_arm=160, b_fore=150, f_thigh=10, b_thigh=-25),
    "overhead": Pose(lean=25, f_arm=110, f_fore=120, b_arm=90, b_fore=110, f_thigh=30, f_shin=0),
    "heavy_ready": Pose(lean=-6, f_arm=10, f_fore=60, b_arm=-30, b_fore=40, f_thigh=25),
    "heavy": Pose(lean=18, f_arm=90, f_fore=92, b_arm=-40, b_fore=-10, f_thigh=35, f_shin=5, b_thigh=-30, b_shin=-35),
    "rush": Pose(lean=35, f_arm=95, f_fore=95, b_arm=-50, b_fore=-30, f_thigh=45, f_shin=10, b_thigh=-40,
                 b_shin=-50),
    "rising": Pose(lean=-5, f_arm=170, f_fore=170, b_arm=-20, b_fore=30, f_thigh=50, f_shin=10, b_thigh=-10,
                   b_shin=-10, lift=8),
    "charge": Pose(lean=40, f_arm=80, f_fore=80, b_arm=70, b_fore=80, f_thigh=50, f_shin=15, b_thigh=-45,
                   b_shin=-55),
    "throw_reach": Pose(lean=15, f_arm=80, f_fore=70, b_arm=70, b_fore=80),
    "throw": Pose(lean=-20, f_arm=160, f_fore=170, b_arm=150, b_fore=160, f_thigh=10, b_thigh=-30),
    "hit": Pose(lean=-25, head=-15, f_arm=-20, f_fore=10, b_arm=-40, b_fore=-20, f_thigh=10, b_thigh=-20),
    "air": Pose(lean=-60, head=-20, f_arm=-60, f_fore=-80, b_arm=-80, b_fore=-90, f_thigh=40, f_shin=30,
                b_thigh=20, b_shin=10, lift=6),
    "down": Pose(lean=-85, head=-5, f_arm=-90, f_fore=-90, b_arm=-100, b_fore=-100, f_thigh=80, f_shin=85,
                 b_thigh=75, b_shin=80, crouch=18),
    "dash": Pose(lean=30, f_arm=50, b_arm=-40, f_thigh=50, f_shin=20, b_thigh=-50, b_shin=-60),
    "backdash": Pose(lean=-20, f_arm=-10, b_arm=-30, f_thigh=10, f_shin=-10, b_thigh=-35, b_shin=-30, lift=4),
}


@dataclass
class Art:
    """A fighter's pictures: rows by pose name and a palette; ``states`` picks the poses for
    standing, walking and the rest (cycled ``fps`` a second), ``moves`` for each move's
    startup, active and recovery (each spread over its frames).

    Pictures drawn from poses keep them: ``poses`` (by frame name) and the ``look`` they were
    drawn in, so :meth:`redraw` can draw them again with another build or changed angles.
    ``costumes`` are other palettes by name (the same pictures in other colours).
    """
    frames: dict[str, list[str]]
    palette: dict[str, str]
    states: dict[str, list[str]] = field(default_factory=dict)
    moves: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    fps: float = 4.0
    poses: dict[str, Pose] = field(default_factory=dict)
    look: Look | None = None
    costumes: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def posed(self) -> bool:
        """Were its pictures drawn from poses (so they can be drawn again)?"""
        return self.look is not None and bool(self.poses)

    def redraw(self, names=None) -> None:
        """Draw the frames made from poses again (only ``names``, if given) in its look.

        :raises HearthValueError: its pictures weren't drawn from poses
        """
        if not self.posed:
            from ..errors import HearthValueError
            raise HearthValueError("these pictures were drawn by hand, not from poses")
        for name in (names if names is not None else self.poses):
            self.frames[name] = draw_pose(self.poses[name], self.look)

    def copy(self) -> "Art":
        """A copy sharing nothing with this one."""
        return Art.from_data(self.to_data())

    def costume(self, name: str | None) -> "Art":
        """A copy in the costume called ``name`` (None or ``"default"``: its own colours).

        :raises HearthValueError: it has no such costume
        """
        art = self.copy()
        if name in (None, "default"):
            return art
        if name not in self.costumes:
            from ..errors import HearthValueError
            raise HearthValueError(f"no costume called {name!r}", value=name)
        art.palette = {**art.palette, **self.costumes[name]}
        return art

    def pose_for(self, state: str, frame: int, move: str | None = None, phase: str | None = None,
                 length: int = 1, at: int = 1) -> list[str] | None:
        """The rows to draw: for a move, its phase's poses spread over the phase (``at`` of
        ``length`` frames); otherwise the state's poses, cycling."""
        names: list[str] = []
        if move is not None and phase:
            names = self.moves.get(move, {}).get(phase, [])
            if names:
                i = min(len(names) - 1, (at - 1) * len(names) // max(1, length))
                return self.frames.get(names[i])
        names = self.states.get(state) or self.states.get("idle") or []
        if not names:
            return None
        i = int(frame / 60 * self.fps) % len(names)
        return self.frames.get(names[i])

    def to_data(self, compact: bool = False) -> dict:
        """As plain data, for a fighter's file. ``compact`` leaves out the pictures that are
        drawn from poses (they're drawn again when it's read), for a file a tenth the size."""
        frames = self.frames
        if compact and self.posed:
            frames = {k: v for k, v in frames.items() if k not in self.poses or draw_pose(self.poses[k], self.look) != v}
        data: dict[str, Any] = {"frames": frames, "palette": self.palette, "states": self.states,
                                "moves": self.moves, "fps": self.fps}
        if self.poses:
            data["poses"] = {name: asdict(p) for name, p in self.poses.items()}
        if self.look is not None:
            data["look"] = asdict(self.look)
        if self.costumes:
            data["costumes"] = self.costumes
        return data

    @classmethod
    def from_data(cls, data: Mapping) -> "Art":
        """:raises CorruptSaveError: it isn't a fighter's art"""
        from ..errors import CorruptSaveError
        try:
            art = cls({k: [str(r) for r in v] for k, v in data.get("frames", {}).items()}, dict(data["palette"]),
                       {k: list(v) for k, v in data.get("states", {}).items()},
                       {k: {p: list(n) for p, n in v.items()} for k, v in data.get("moves", {}).items()},
                       float(data.get("fps", 4.0)),
                       {k: Pose(**{f: float(v) for f, v in _known(Pose, p).items()})
                        for k, p in data.get("poses", {}).items()},
                       Look(**_known(Look, data["look"])) if data.get("look") else None,
                       {k: {a: str(c) for a, c in v.items()} for k, v in data.get("costumes", {}).items()})
            if art.posed:                                 # pictures left out of a compact file
                art.redraw([k for k in art.poses if k not in art.frames])
            return art
        except (KeyError, TypeError, AttributeError, ValueError) as e:
            raise CorruptSaveError(f"not a fighter's art: {e}", cause=e) from e


def sample_art(look: Look = Look()) -> Art:
    """The sample fighter's art: every pose in :data:`POSES` drawn in ``look``."""
    return Art({name: draw_pose(p, look) for name, p in POSES.items()}, look.palette, poses=dict(POSES), look=look,
               states={"idle": ["idle", "idle2"], "walk": ["walk", "walk2"], "side": ["walk2", "walk"],
                       "crouch": ["crouch"],
                       "hitstun": ["hit"], "blockstun": ["block"], "crouch_blockstun": ["crouch_block"],
                       "air": ["air"], "down": ["down"], "grabbed": ["hit"]},
               moves={"jab": {"startup": ["jab_ready"], "active": ["jab"], "recovery": ["jab", "jab_ready"]},
                      "kick": {"startup": ["kick_ready"], "active": ["kick"], "recovery": ["kick", "kick_ready"]},
                      "sweep": {"startup": ["crouch"], "active": ["sweep"], "recovery": ["sweep", "crouch"]},
                      "overhead": {"startup": ["overhead_up"], "active": ["overhead"], "recovery": ["overhead"]},
                      "heavy": {"startup": ["heavy_ready"], "active": ["heavy"], "recovery": ["heavy", "idle"]},
                      "rush": {"startup": ["dash"], "active": ["rush"], "recovery": ["rush", "idle"]},
                      "rising": {"startup": ["crouch"], "active": ["rising"], "recovery": ["rising", "air", "crouch"]},
                      "charge": {"startup": ["crouch"], "active": ["charge"], "recovery": ["charge", "idle"]},
                      "throw": {"startup": ["throw_reach"], "active": ["throw_reach"], "recovery": ["throw", "idle"]},
                      "inferno": {"startup": ["crouch", "charge"], "active": ["rush", "charge"],
                                  "recovery": ["rush", "idle"]},
                      "dash": {"active": ["dash"], "recovery": ["idle"]},
                      "backdash": {"active": ["backdash"], "recovery": ["idle"]}})


__all__ = ["Art", "BUILD", "HEIGHT", "LETTERS", "Look", "POSES", "Pose", "WIDTH", "draw_pose", "sample_art"]
