"""Versus: rounds of a fight, a computer opponent, and a scene to play it in.

:class:`Match` runs a whole match on top of :class:`~hearthglyph.engine.fight.Fight`: rounds
with a timer, the calls between them, wins counted until someone has enough, meter carried from
round to round. :class:`Cpu` plays one side at a ``level`` from 1 to 8: it reacts after a delay,
blocks what it sees coming (high or low, more often the higher the level), punishes what it
blocked, keeps to the range of its moves, combos off a hit, throws and breaks throws, and
spends a full meter. :class:`VersusScene` is the fight on screen: two pictures on a stage,
health bars, meter, timer and round wins, calls from an :class:`~hearthglyph.term.bigtext.
Announcer`, sparks where blows land, a shake for the heavy ones, and sounds.

    hearthglyph versus [P1.json [P2.json]] [--level N] [--two]
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthValueError
from ..term import Key, Scene, Surface, key_hints
from ..term.bigtext import Announcer
from ..term.particles import ParticleSystem, hit_spark, spark
from ..term.pixels import PixelCanvas, pixel_mode
from .fight import DOWN, FPS, LANE, METER, PROXIMITY, SIDE_SPEED, TRAINEE, Character, Fight, Fighter, Intent, Move, _checksum, overlap
from .stage import Stage, stage as _stage

#: The stage's width in pixels, and how much of it is seen at once.
STAGE, VIEW = 320.0, 200.0
#: The sky while a super starts.
FLASH = ("#200818", "#601018", "#a02818")
#: Frames for the calls before a round, and after a knockout or time up.
INTRO, OUTRO = 120, 150
#: Every sound a fight makes, by its name in the sound player's library.
SOUNDS = ("hit", "bump", "thud", "whoosh", "powerup", "explosion", "victory", "defeat")


class Match:
    """A match: rounds of a fight until one side has won ``rounds`` of them.

    :param p1: the left fighter; ``p2`` the right
    :param rounds: wins needed
    :param seconds: each round's timer (None: no timer)
    :param width: the stage's width
    :param lanes: fighters can sidestep (see :class:`~hearthglyph.engine.fight.Fight`)

    ``phase`` is ``"intro"`` (the calls; nobody moves), ``"fight"``, ``"ko"`` or ``"time"``
    (the round's over; the fight plays out with nobody pressing anything), then ``"over"``.
    Each :meth:`step` returns the fight's events plus the match's own: ``("round", n)``,
    ``("fight",)``, ``("time",)``, ``("perfect", winner)`` (a round won unhurt, just before)
    ``("round_won", winner or None)`` and
    ``("match", winner or None)`` (None: a draw).

    :meth:`snapshot` keeps the match as it stands and :meth:`restore` goes back to it, from any
    frame to any other, rounds and all.
    """

    def __init__(self, p1: Character = TRAINEE, p2: Character = TRAINEE, rounds: int = 2,
                 seconds: int | None = 99, width: float = STAGE, lanes: bool = False):
        if rounds < 1:
            raise HearthValueError("a match needs at least one round to win", value=rounds)
        if seconds is not None and seconds < 1:
            raise HearthValueError("a timer needs at least a second", value=seconds)
        self.characters = (p1, p2)
        self.rounds, self.seconds, self.width, self.lanes = rounds, seconds, float(width), lanes
        self.wins = [0, 0]
        self.round = 0
        self.winner: int | None = None
        self.meters = [0, 0]
        self.fight: Fight
        self.next_round()

    def next_round(self) -> None:
        """Set up the next round: both back at the start, full health, the meters kept."""
        self.round += 1
        a = Fighter(self.characters[0], self.width / 2 - 40, 1)
        b = Fighter(self.characters[1], self.width / 2 + 40, -1)
        a.meter, b.meter = self.meters
        self.fight = Fight(a, b, self.width, lanes=self.lanes)
        self.phase = "intro"
        self.frame = 0
        self.timer = (self.seconds or 0) * FPS

    @property
    def fighters(self) -> list[Fighter]:
        return self.fight.fighters

    @property
    def time_left(self) -> int | None:
        """Whole seconds left on the timer (None with no timer)."""
        return None if self.seconds is None else -(-self.timer // FPS)

    @property
    def over(self) -> bool:
        return self.phase == "over"

    def step(self, a: Intent = Intent(), b: Intent = Intent()) -> list[tuple]:
        """One frame. Intents count only while the round is on."""
        events: list[tuple] = []
        self.frame += 1
        if self.phase == "over":
            return events
        if self.phase == "intro":
            if self.frame == 1:
                events.append(("round", self.round))
            self.fight.step()
            if self.frame >= INTRO:
                self.phase, self.frame = "fight", 0
                events.append(("fight",))
            return events
        if self.phase == "fight":
            events += self.fight.step(a, b)
            if self.fight.hitstop == 0 and self.seconds is not None:
                self.timer -= 1
            if self.fight.over:
                self.phase, self.frame = "ko", 0
                if not any(e[0] == "ko" for e in events):
                    events.append(("ko", next(i for i, f in enumerate(self.fighters) if f.hp <= 0)))
            elif self.seconds is not None and self.timer <= 0:
                self.phase, self.frame = "time", 0
                events.append(("time",))
            return events
        events += self.fight.step()                      # the round's over: it plays out
        if self.frame >= OUTRO and all(f.state in ("idle", "down") or f.hp <= 0 for f in self.fighters):
            events += self._end_round()
        return events

    def snapshot(self) -> tuple:
        """The match as it stands (rounds, wins, timer and the fight), as plain values nothing
        changes later, for :meth:`restore`."""
        return (self.phase, self.frame, self.timer, self.round, tuple(self.wins), tuple(self.meters), self.winner,
                self.fight.snapshot())

    def restore(self, saved: tuple) -> None:
        """Go back (or forward) to a :meth:`snapshot` of this match, or of one between the same
        fighters with the same rules: the same intents from there play out exactly the same.

        :raises HearthValueError: it isn't a match's snapshot, or its fighters are others
        """
        if len(saved) != 8:
            raise HearthValueError("that isn't a match's snapshot")
        self.fight.restore(saved[7])                      # the one that can refuse goes first
        self.phase, self.frame, self.timer, self.round, wins, meters, self.winner = saved[:7]
        self.wins, self.meters = list(wins), list(meters)

    def checksum(self) -> int:
        """A number for the match as it stands, the same on every computer: compare two to see
        whether both sides have the same match."""
        return _checksum(self.snapshot())

    def round_winner(self) -> int | None:
        """Who's winning the round now: whoever has more health left (None: level)."""
        a, b = (f.hp / f.character.hp for f in self.fighters)
        return None if a == b else (0 if a > b else 1)

    def _end_round(self) -> list[tuple]:
        who = self.round_winner()
        if who is None:
            self.wins[0] += 1
            self.wins[1] += 1
        else:
            self.wins[who] += 1
        unhurt = who is not None and self.fighters[who].hp == self.fighters[who].character.hp
        out: list[tuple] = ([("perfect", who)] if unhurt else []) + [("round_won", who)]
        self.meters = [f.meter for f in self.fighters]
        if max(self.wins) >= self.rounds:
            self.phase = "over"
            a, b = self.wins
            self.winner = None if a == b else (0 if a > b else 1)
            out.append(("match", self.winner))
        else:
            self.next_round()
        return out


# ----------------------------------------------------------------------- the computer
def reach(move: Move) -> float:
    """How far in front a move's hit boxes reach, from the feet, with what it moves forward."""
    if not move.hit:
        return 0.0
    front = max(b.x + b.w for b in move.hit)
    return front + max(0.0, move.advance) * (move.startup + move.active / 2)


@dataclass
class Level:
    """How well the computer plays: frames before it reacts, how often it blocks, guesses a
    low or overhead right, punishes, combos and breaks throws, how keen it is to attack (the
    chance each frame, once in range), and how many frames it ``rest`` s after starting an attack
    before it starts another of its own accord."""
    react: int
    block: float
    read: float
    punish: float
    combo: float
    tech: float
    keen: float
    rest: int = 0


#: Levels 1 (easy) to 8 (hard).
LEVELS = {n: Level(react=round(24 - 2.3 * (n - 1)), block=0.12 + 0.11 * (n - 1), read=0.3 + 0.09 * (n - 1),
                   punish=0.08 + 0.12 * (n - 1), combo=0.08 + 0.12 * (n - 1), tech=0.05 + 0.12 * (n - 1),
                   keen=0.015 + 0.01 * (n - 1), rest=round(50 - 5 * (n - 1)))
          for n in range(1, 9)}


class Cpu:
    """The computer, playing fighter ``me`` (0 or 1) of a :class:`Fight` at ``level`` 1–8.

    It sees the other fighter as they were ``react`` frames ago (what they're doing, not their
    exact position); each frame :meth:`intent` gives what it does.
    """

    def __init__(self, me: int = 1, level: int = 4, seed: int | None = None):
        if level not in LEVELS:
            raise HearthValueError("the computer's level is from 1 to 8", value=level)
        self.me, self.level, self.skill = me, level, LEVELS[level]
        self.rng = random.Random(seed)
        self.seen: list[tuple] = []                      # what it saw, frame by frame
        self.plan: list[Intent] = []                     # what it's going to do next
        self.guard: tuple[int, bool] | None = None       # (the move it's decided about, block it?)
        self.wait = 0
        self.cool = 0                                    # frames before it attacks of its own accord

    def _see(self, other: Fighter) -> tuple:
        return (other.state, other.move, other.frame, other.phase, other.blocking)

    def intent(self, fight: Fight) -> Intent:
        """What it does this frame."""
        me, other = fight.fighters[self.me], fight.fighters[1 - self.me]
        self.cool = max(0, self.cool - 1)
        self.seen.append(self._see(other))
        del self.seen[:-60]
        if fight.hitstop:
            return self._held(me)
        state, move, frame, phase, blocking = self.seen[max(0, len(self.seen) - 1 - self.skill.react)]
        dist = abs(other.x - me.x)
        back = -me.facing
        ch = me.character
        if me.state == "grabbed":                        # break it, if it sees it in time
            if me.frame == min(6, max(2, self.skill.react // 3)) and self.rng.random() < self.skill.tech:
                return Intent(button=ch.throw_button)
            return Intent()
        if me.state == "attack" and me.connected and other.state in ("hitstun", "air") and me.move:
            follow = self._follow(me)                    # hit: carry on into a combo
            if follow and self.rng.random() < self.skill.combo:
                return Intent(attack=follow)
        if state == "attack" and move is not None and move.hit and dist < PROXIMITY \
                and phase in ("startup", "active"):      # something's coming: guard it?
            key = id(move) ^ (other.clock - frame)
            if self.guard is None or self.guard[0] != key:
                self.guard = (key, self.rng.random() < self.skill.block)
            if fight.lanes and me.actionable and not move.tracks \
                    and move.startup - frame - self.skill.react >= LANE / SIDE_SPEED \
                    and self.rng.random() < self.skill.read * 0.5:
                self.guard = (key, False)
                return Intent(side=self.rng.choice((-1, 1)))     # step out of its way
            if self.guard[1] and me.actionable:
                right = self.rng.random() < self.skill.read
                low = (move.guard == "low") == right
                return Intent(dx=back, crouch=low)
        if me.state == "blockstun":
            return Intent(dx=back, crouch=me.crouching)
        if not me.actionable:
            return self._held(me)
        if other.state == "attack" and phase == "recovery" and move is not None:   # punish
            left = move.total - frame
            fast = self._best(me, dist, within=left - 1, out_of_line=abs(other.z - me.z) > LANE)
            if fast and self.rng.random() < self.skill.punish:
                return Intent(attack=fast)
        if self.plan:
            return self.plan.pop(0)
        if self.wait > 0:
            self.wait -= 1
            return Intent()
        if me.meter >= METER:                            # a full meter: spend it
            sup = [n for n, m in ch.moves.items() if m.meter and m.meter <= me.meter and reach(m) + 8 >= dist]
            if sup and not self.cool and self.rng.random() < self.skill.keen:
                self.cool = self.skill.rest
                return Intent(attack=sup[0])
        if other.state in ("down",) and other.frame > DOWN - 20:
            return Intent()                              # let them get up
        best = self._best(me, dist, out_of_line=abs(other.z - me.z) > LANE)
        if best and not self.cool and self.rng.random() < self.skill.keen:
            self.cool = self.skill.rest
            if blocking and "throw" in ch.moves and dist < reach(ch.moves["throw"]) + 6 and self.rng.random() < 0.4:
                return Intent(attack="throw")
            return Intent(attack=best)
        near = min((reach(m) for m in ch.moves.values() if m.hit and not m.meter and not m.throw), default=20)
        far = max((reach(m) for m in ch.moves.values() if m.hit and not m.meter), default=30)
        if dist > far + 10:                              # come closer; now and then a dash
            if "dash" in ch.moves and self.rng.random() < 0.02:
                return Intent(attack="dash")
            return Intent(dx=me.facing)
        if dist < near and self.rng.random() < 0.3:
            self.plan = [Intent(dx=back)] * self.rng.randint(4, 14)
            return self.plan.pop(0)
        roll = self.rng.random()
        if fight.lanes and roll < 0.012 + 0.002 * self.level:  # a step to the side, to see what comes
            return Intent(side=self.rng.choice((-1, 1)))
        if roll < 0.03:
            self.wait = self.rng.randint(5, 25)
            return Intent()
        if roll < 0.06:
            self.plan = [Intent(dx=me.facing)] * self.rng.randint(4, 12)
        return Intent()

    def _held(self, me: Fighter) -> Intent:
        return Intent(dx=-me.facing, crouch=me.crouching) if me.state == "blockstun" else Intent()

    def _best(self, me: Fighter, dist: float, within: int | None = None, out_of_line: bool = False) -> str | None:
        """A move that would reach from here (and comes out within ``within`` frames, if given),
        cheap ones (no meter) only, tracking ones if the other is ``out_of_line``; a little
        randomness in which."""
        ok = []
        for name, m in me.character.moves.items():
            if not m.hit or m.meter or m.throw or (out_of_line and not m.tracks):
                continue
            if within is not None and m.startup > within:
                continue
            if reach(m) + 8 >= dist:
                ok.append((m.startup + self.rng.random() * 6, name))
        return min(ok)[1] if ok else None

    def _follow(self, me: Fighter) -> str | None:
        names = [n for n in me.character.moves if me.can_cancel(n) and not me.character.moves[n].meter]
        return self.rng.choice(names) if names else None


# ----------------------------------------------------------------------------- replays
@dataclass
class FightReplay:
    """A whole match, kept to watch again: both fighters, the stage, the rules, and what each
    side did every frame (the fight is the same every time it's played from these)."""
    p1: Character
    p2: Character
    stage: Stage
    rounds: int = 2
    seconds: int | None = 99
    lanes: bool = False
    frames: list = field(default_factory=list)          # [(Intent, Intent), ...]
    winner: int | None = None
    names: tuple[str, str] = ("P1", "P2")

    def to_data(self) -> dict:
        runs: list[list] = []                              # frames run-length packed
        for a, b in self.frames:
            pair = [a.to_data(), b.to_data()]
            if runs and runs[-1][1:] == pair:
                runs[-1][0] += 1
            else:
                runs.append([1, *pair])
        return {"format": 1, "p1": self.p1.to_data(), "p2": self.p2.to_data(), "stage": self.stage.to_data(),
                "rounds": self.rounds, "seconds": self.seconds, "lanes": self.lanes, "winner": self.winner,
                "names": list(self.names), "frames": runs}

    @classmethod
    def from_data(cls, data: dict) -> "FightReplay":
        """:raises CorruptSaveError: it isn't a fight replay"""
        from ..errors import CorruptSaveError
        try:
            frames = [(Intent.from_data(a), Intent.from_data(b)) for n, a, b in data["frames"] for _ in range(int(n))]
            return cls(Character.from_data(data["p1"]), Character.from_data(data["p2"]), Stage.from_data(data["stage"]),
                       int(data["rounds"]), data.get("seconds"), bool(data.get("lanes")), frames, data.get("winner"),
                       tuple(data.get("names", ("P1", "P2"))))
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a fight replay: {e}", cause=e) from e

    def save(self, path: Any) -> Path:
        """:raises StorageError: it can't be written"""
        from ..term.store import atomic_write
        return atomic_write(path, json.dumps(self.to_data(), separators=(",", ":")) + "\n")

    @classmethod
    def load(cls, path: Any) -> "FightReplay":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a fight replay"""
        from ..errors import CorruptSaveError, StorageError
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't a fight replay", cause=e, path=str(path)) from e
        return cls.from_data(data)


# ------------------------------------------------------------------------ the scene
#: Keys for one player (arrows and z x c v), and for two on one keyboard.
#: (Up sidesteps into the screen when the match has lanes; down twice steps out.)
ONE = {"left": "left", "right": "right", "down": "down", "up": "up", "buttons": ("z", "x", "c", "v")}
TWO = ({"left": "a", "right": "d", "down": "s", "up": "w", "buttons": ("f", "g", "h", "t")},
       {"left": "left", "right": "right", "down": "down", "up": "up", "buttons": ("j", "k", "l", "i")})


class VersusScene(Scene):
    """A match on screen.

    :param p1: the left fighter; ``p2`` the right (a second costume if it's the same one)
    :param level: the computer's level for the right side (None: two players)
    :param left_level: the computer for the left side too (watch two computers)
    :param rounds: wins needed; ``seconds`` the timer
    :param stage: a :class:`~hearthglyph.engine.stage.Stage`, a built-in stage's key or a stage file
    :param lanes: fighters can sidestep (up into the screen, down twice out of it)
    :param back: called with the winner (0, 1 or None) when leaving, instead of quitting
    :param replay: a :class:`FightReplay` to watch instead of fighting
    :param replays: a folder to save replays in (``s`` once a match is over), or None
    :param sounds: a sound player (``play(name)``), or None
    """
    animated = True
    key_latch = 0.4
    rounds_shown = True                                   # the round dots and number in the HUD

    def __init__(self, p1: Character = TRAINEE, p2: Character | None = None, level: int | None = 3,
                 left_level: int | None = None, rounds: int = 2, seconds: int | None = 99,
                 mode: str | None = None, back: Callable[[int | None], Any] | None = None, sounds=None,
                 seed: int | None = None, stage: "Stage | str | None" = None, lanes: bool = False,
                 replay: "FightReplay | None" = None, replays: "str | Path | None" = None):
        if replay is not None:
            p1, p2, stage, lanes = replay.p1, replay.p2, replay.stage, replay.lanes
            rounds, seconds, level, left_level = replay.rounds, replay.seconds, None, None
        self.replay = replay
        self.replays = Path(replays) if replays is not None else None
        self.frames: list = []                            # what each side did, every frame (for a replay)
        self.saved: Path | None = None
        self.fast = False
        p2 = p2 if p2 is not None else p1
        if replay is None and (p2 is p1 or p2.to_data() == p1.to_data()):
            p2 = _second_look(p1)
        self.stage = _stage(stage)
        self.match = Match(p1, p2, rounds, seconds, self.stage.width, lanes)
        self.time = 0.0
        self.cpus: list[Cpu | None] = [Cpu(0, left_level, seed) if left_level else None,
                                       Cpu(1, level, None if seed is None else seed + 1) if level else None]
        self.keys = {(False, True): (ONE, None), (False, False): TWO, (True, False): (None, ONE),
                     (True, True): (None, None)}[(self.cpus[0] is not None, self.cpus[1] is not None)]
        if replay is not None:
            self.keys = (None, None)
        self.mode = mode or pixel_mode()
        self.back, self.sounds = back, sounds
        self.pressed: list[list[str]] = [[], []]
        self.sidestep = [0, 0]
        self.clock = 0.0
        self.paused = False
        self.shake = 0
        self.flash = 0
        self.combo = ["", ""]
        self.combo_t = [0, 0]
        self.particles = ParticleSystem(max_particles=800, seed=seed)
        self.spark_at: list[tuple[float, float, bool, int]] = []
        self.announcer = Announcer(on_slam=self._slam)
        self.rng = random.Random(seed)

    @property
    def finished(self) -> bool:
        """Is the match over, for a rematch or to leave?"""
        return self.match.over

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("escape", "p"):
            self.paused = not self.paused
            return True
        if self.paused and k == "q" or self.finished and k in ("q", "escape"):
            self.leave()
            return True
        if self.finished and k == "enter":
            self.rematch()
            return True
        if self.finished and k == "s" and self.replay is None:
            self.save_replay()
            return True
        if self.replay is not None and k == "f":
            self.fast = not self.fast
            return True
        for i, keys in enumerate(self.keys):
            if keys and k in keys["buttons"]:
                self.pressed[i].append(k)
                return True
            if keys and k == keys["up"] and self.match.lanes and not ev.repeat:
                self.sidestep[i] = 1
                return True
        return k in ("left", "right", "down", "up", "a", "d", "s", "w")

    def leave(self) -> None:
        if self.back is not None:
            self.back(self.match.winner)
        else:
            self.app.quit()

    def rematch(self) -> None:
        """Again (a replay: from the start)."""
        a, b = self.match.characters
        self.match = Match(a, b, self.match.rounds, self.match.seconds, self.stage.width, self.match.lanes)
        self.frames, self.saved = [], None
        self.cpus = [Cpu(c.me, c.level) if c else None for c in self.cpus]
        self.announcer.clear()

    def intent(self, i: int) -> Intent:
        cpu = self.cpus[i]
        if cpu is not None:
            return cpu.intent(self.match.fight)
        keys = self.keys[i]
        held = getattr(self.app, "held", None)
        if keys is None or held is None:
            return Intent()
        dx = held.axis(keys["left"], keys["right"])
        button = None
        if self.pressed[i]:                            # the player's buttons, as theirs
            button = ("z", "x", "c", "v")[keys["buttons"].index(self.pressed[i].pop(0))]
        side, self.sidestep[i] = self.sidestep[i], 0
        return Intent(dx=dx, crouch=held.is_held(keys["down"]), button=button, side=side)

    # --------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.time += dt
        self.particles.update(dt)
        self.announcer.update(dt)
        if self.paused:
            return
        self.clock += dt
        while self.clock >= 1 / FPS:
            self.clock -= 1 / FPS
            for _ in range(4 if self.fast else 1):
                self.step()

    def to_replay(self) -> FightReplay:
        """The match so far, to watch again."""
        a, b = self.match.characters
        return FightReplay(a, b, self.stage, self.match.rounds, self.match.seconds, self.match.lanes,
                           list(self.frames), self.match.winner, (self._name(0), self._name(1)))

    def save_replay(self, path: "str | Path | None" = None) -> Path | None:
        """Save the match as a replay: to ``path``, or a new file in the ``replays`` folder.
        Returns where (None with nowhere to save)."""
        if path is None:
            if self.replays is None:
                return None
            import time
            path = self.replays / time.strftime("fight-%Y%m%d-%H%M%S.json")
        try:
            self.saved = self.to_replay().save(path)
        except Exception as e:                            # say so, and carry on
            if self.app is not None:
                self.app.toast(f"Couldn't save the replay: {e}", "warn", 3)
            return None
        if self.app is not None:
            self.app.toast(f"Saved {self.saved.name}", "good", 2)
        return self.saved

    def step(self) -> list[tuple]:
        """One frame of the match."""
        m = self.match
        if self.replay is not None:
            n = len(self.frames)
            intents = list(self.replay.frames[n]) if n < len(self.replay.frames) else [Intent(), Intent()]
        else:
            intents = [self.intent(0), self.intent(1)] if m.phase == "fight" else [Intent(), Intent()]
        self.frames.append(tuple(intents))
        if m.phase != "fight":
            self.pressed = [[], []]
        events = m.step(*intents)
        self.fade()
        self.show(events)
        return events

    def fade(self) -> None:
        """A frame's worth less of the shake, the flash and the combo counts."""
        self.shake = max(0, self.shake - 1)
        self.flash = max(0, self.flash - 1)
        for i in (0, 1):
            self.combo_t[i] = max(0, self.combo_t[i] - 1)

    def yours(self) -> list[int]:
        """The sides played by people here."""
        return [i for i, c in enumerate(self.cpus) if c is None]

    def show(self, events: list[tuple]) -> None:
        """The calls, sparks and sounds for what happened."""
        m = self.match
        for kind, *rest in events:
            if kind == "round":
                last = max(m.wins) == m.rounds - 1 and min(m.wins) == m.rounds - 1
                self.announcer.say("FINAL ROUND" if last and m.round > 1 else f"ROUND {rest[0]}", hold=0.8)
            elif kind == "fight":
                self.announcer.say("FIGHT!", hold=0.5)
            elif kind in ("hit", "block", "throw"):
                c = rest[0]
                self._spark(c.attacker, kind == "block", c.damage)
                if kind != "block" and c.combo > 1:
                    self.combo[c.attacker] = f"{c.combo} HITS"
                    self.combo_t[c.attacker] = 90
                self._play("bump" if kind == "block" else ("thud" if c.damage >= 90 else "hit"))
                if c.damage >= 90 and kind != "block":
                    self.shake = 8
            elif kind == "side":
                self._play("whoosh")
            elif kind == "super":
                self.flash = 18
                self._play("powerup")
            elif kind == "ko" and m.phase == "ko":
                self.announcer.say("K.O.", hold=1.4)
                self.shake = 14
                self._play("explosion")
            elif kind == "time":
                self.announcer.say("TIME", hold=1.2)
            elif kind == "perfect":
                self.announcer.say("PERFECT", style="drop", hold=1.0)
            elif kind == "match":
                who = rest[0]
                text = "DRAW" if who is None else (self._name(who) + " WINS")
                self.announcer.say(text, style="slide", hold=99)
                you = self.yours()
                self._play("victory" if who in you or (not you and who is not None) else "defeat")

    def _name(self, i: int) -> str:
        if self.replay is not None:
            return self.replay.names[i]
        if self.cpus[i] is None and self.cpus[1 - i] is not None:
            return "YOU"
        return f"P{i + 1}"

    def on_enter(self) -> None:
        """Have the sounds made before they're needed: the ones that end a round are long."""
        prepare = getattr(self.sounds, "prepare", None)
        if prepare is not None:
            self.app.run_in_thread(prepare, *SOUNDS, on_error=lambda _e: None)

    def _play(self, name: str) -> None:
        if self.sounds is not None:
            try:
                self.sounds.play(name)
            except Exception:                            # sound is never worth stopping a fight for
                pass

    def _slam(self, text: str) -> None:
        if text in ("FIGHT!", "K.O."):
            self.shake = max(self.shake, 6)

    def _spark(self, attacker: int, blocked: bool, damage: int) -> None:
        """Remember where the blow landed (between the hit box and the one hit)."""
        f, o = self.match.fighters[attacker], self.match.fighters[1 - attacker]
        boxes = [b.at(f.x, f.y, f.facing) for b in (f.move.hit if f.move else ())]
        hurt = o.character.stand_hurt[0].at(o.x, o.y, o.facing)
        x, y = (f.x + o.x) / 2, 30.0
        for b in boxes:                                     # the middle of where they meet
            if overlap(b, hurt):
                x = (max(b[0], hurt[0]) + min(b[2], hurt[2])) / 2
                y = (max(b[1], hurt[1]) + min(b[3], hurt[3])) / 2
                break
        self.spark_at.append((x, y, blocked, damage))

    # --------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        rows = max(6, H - 4)
        c = PixelCanvas.for_cells(W, rows, self.mode, fill="#0c0e14")
        px, ox, k = self.draw_stage(c)
        self.announcer.draw(c)
        dx = self.rng.choice((-1, 1)) if self.shake else 0
        c.draw(s, dx, 3)
        cols, crow = W / c.width, rows / c.height
        for x, y, blocked, damage in self.spark_at:     # sparks, in cells over the picture
            sx, sy = px(x, y)
            at = (sx * cols + dx, 3 + sy * crow)
            self.particles.add(hit_spark(at) if blocked or damage < 90 else spark(at, floor=3 + rows - 1))
        self.spark_at.clear()
        self.particles.draw(s)
        self.draw_marks(s, lambda x, y: (px(x, y)[0] * cols, 3 + px(x, y)[1] * crow))
        self.draw_hud(s, W)
        if self.paused:
            msg = " paused · esc carries on · q leaves "
            s.text(max(0, (W - len(msg)) // 2), H // 2, msg, "bold #10141c on #ffd27a")
        if self.replay is not None:
            badge = " ▶ REPLAY " + ("×4 " if self.fast else "")
            s.text(W - len(badge) - 1, 3, badge, "bold #10141c on #ffd27a")
        key_hints(s, H - 1, self.hints(), 1)

    def label(self, i: int) -> str:
        """The name over a side's health."""
        return self.match.fighters[i].character.name.upper()

    def draw_marks(self, s: Surface, at: Callable[[float, float], tuple[float, float]]) -> None:
        """Anything to draw over the fight (nothing, here): ``at(x, y)`` is where a point of the
        stage is on screen, in cells."""

    def hints(self) -> list[tuple[str, str]]:
        """The keys shown along the bottom."""
        if self.replay is not None:
            return [("enter", "watch again"), ("q", "leave")] if self.finished else \
                [("f", "fast" if not self.fast else "normal"), ("esc", "pause")]
        if self.finished:
            hints = [("enter", "rematch"), ("q", "leave")]
            if self.replays is not None:
                hints.insert(1, ("s", "saved" if self.saved else "save the replay"))
            return hints
        hints = []
        for i, keys in enumerate(self.keys):
            if keys:
                b = keys["buttons"]
                who = "" if self.keys[1 - i] is None else f"P{i + 1} "
                hints.append((f"{who}{keys['left']}/{keys['right']}/{keys['down']}", "move"))
                hints.append((" ".join(b), "attack"))
                if self.match.lanes:
                    up = "↑" if keys["up"] == "up" else keys["up"]
                    down = "↓↓" if keys["down"] == "down" else keys["down"] * 2
                    hints.append((f"{up} / {down}", "sidestep"))
        return hints + [("esc", "pause")]

    def draw_stage(self, c: PixelCanvas):
        m = self.match
        view = min(m.width, VIEW)
        k = c.width / view
        mid = sum(f.x for f in m.fighters) / 2
        ox = min(max(mid - view / 2, 0.0), m.width - view)
        floor = c.height - 4

        def px(x: float, y: float) -> tuple[int, int]:
            return int((x - ox) * k), int(floor - y * k / c.aspect)
        self.stage.draw(c, ox, k, floor, self.time, sky=FLASH if self.flash else None)
        a, b = m.fighters
        order = (1, 0) if a.state == "attack" else (0, 1)
        if a.z != b.z:                                   # the one further in first
            order = (0, 1) if a.z > b.z else (1, 0)
        for i in order:
            self.draw_fighter(c, m.fighters[i], px)
        return px, ox, k

    _mirror: dict = {}

    def draw_fighter(self, c: PixelCanvas, f: Fighter, px) -> None:
        rows = f.sprite()
        if rows is None:
            for (x0, y0, x1, y1) in f.hurtboxes():
                ax, ay = px(x0, y1)
                bx, by = px(x1, y0)
                c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), "#c8c0b0", fill=True)
            return
        if f.facing < 0:
            hit = self._mirror.get(id(rows))
            if hit is None or hit[0] is not rows:
                hit = (rows, [r[::-1] for r in rows])
                self._mirror[id(rows)] = hit
            rows = hit[1]
        palette = f.character.art.palette
        if f.state == "hitstun" and f.frame <= 2:
            palette = {k: "#ffffff" for k in palette}
        w, h = len(rows[0]), len(rows)
        lift = f.z * 0.5                                 # further in: higher up, a shadow beneath
        if f.z:
            sx, sy = px(f.x, lift)
            rx = max(1, (px(f.x + 10, 0)[0] - px(f.x, 0)[0]))
            c.ellipse(sx, sy, rx, max(1, rx // 4), "#1a1014", fill=True)
        left, top = px(f.x - w / 2, f.y + h + lift)
        right, bottom = px(f.x + w / 2, f.y + lift)
        c.blit_scaled(left, top + 1, rows, palette, right - left, bottom - top)

    def draw_hud(self, s: Surface, W: int) -> None:
        m = self.match
        for row in range(3):
            s.text(0, row, " " * W, "on #0c0e14")
        t = m.time_left
        mid = f"{t:02d}" if t is not None else "∞"
        half = max(6, (W - len(mid) - 4) // 2)
        for i, f in enumerate(m.fighters):
            frac = max(0.0, f.hp / f.character.hp)
            n = round(frac * (half - 2))
            bar = "█" * n
            colour = "#5ad06a" if frac > 0.5 else ("#e0c040" if frac > 0.25 else "#e04a3a")
            if i == 0:
                x = 1
                s.text(x, 0, "▁" * (half - 2), "#5a2a2a")
                s.text(x, 0, bar, colour)
                name = self.label(i)
                s.text(1, 1, name[: half - 8], "bold #f0e0c0")
                if self.rounds_shown:
                    s.text(half - 6, 1, " ".join("●" if j < m.wins[0] else "○" for j in range(m.rounds)), "#ffd27a")
            else:
                x = W - half + 1
                s.text(x, 0, "▁" * (half - 2), "#5a2a2a")
                s.text(x + (half - 2 - n), 0, bar, colour)
                name = self.label(i)
                s.text(W - 1 - len(name[: half - 8]), 1, name[: half - 8], "bold #f0e0c0")
                if self.rounds_shown:
                    s.text(x, 1, " ".join("●" if j < m.wins[1] else "○" for j in range(m.rounds)), "#ffd27a")
            meter = round(f.meter / METER * 10)
            full = f.meter >= METER
            text = ("SUPER " if full else "meter ") + "▰" * meter + "▱" * (10 - meter)
            style = ("bold #ffd27a" if full else "#8a7a5a") + " on #0c0e14"
            s.text(1 if i == 0 else W - 1 - len(text), 2, text, style)
            if self.combo_t[i]:
                s.text(1 if i == 0 else W - 1 - len(self.combo[i]), 4, self.combo[i], "bold #ffd27a")
        s.text((W - len(mid)) // 2, 0, mid, "bold #f0e0c0 on #0c0e14")
        if self.rounds_shown:
            s.text((W - 7) // 2, 1, f"round {m.round}", "#a8a090 on #0c0e14")



def _second_look(ch: Character) -> Character:
    """The same fighter in other colours (its first costume, or a tint), so the two can be told apart."""
    if ch.art is None:
        return ch
    if ch.art.costumes:
        return replace(ch, art=ch.art.costume(next(iter(ch.art.costumes))))
    art = ch.art.copy()
    from ..term.chroma import rotate
    art.palette = {k: rotate(v, 150) if k in ("b", "c", "d") else v for k, v in art.palette.items()}
    art.palette.update({"b": "#34508a", "c": "#22345a"} if "b" in art.palette else {})
    return replace(ch, art=art)


__all__ = ["Cpu", "FLASH", "FightReplay", "INTRO", "LEVELS", "Level", "Match", "ONE", "OUTRO", "SOUNDS", "STAGE", "TWO", "VIEW", "VersusScene",
           "reach"]
