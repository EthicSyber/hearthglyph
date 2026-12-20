"""Training mode: a fight with nothing at stake, and everything about it shown.

:class:`TrainingScene` is a versus match without a timer, rounds or knockouts: health comes
back once a combo is over, meter can stay full, and a dummy does what you set:

- ``1`` what it does: stand, crouch, block everything, block low, block after the first hit,
  block now and then, or fight back (the computer at level 4);
- ``2`` whether it breaks throws; ``3`` whether health comes back; ``4`` whether your meter
  stays full; ``b`` hit and hurt boxes over the pictures;
- ``7`` take control of the dummy and record what it does (``7`` again to stop), ``8`` play the
  recording back over and over (``8`` again to stop): practise against your own setups;
- ``r`` both back to the middle; ``shift`` + ``r`` (``R``) into the corner.

On screen: what your last move did (its advantage, played out, against what the book says),
your combo and its damage, and your inputs, newest first.

    hearthglyph training [FIGHTER.json] [--stage NAME] [--lanes]
"""
from __future__ import annotations

from typing import Any, Callable

from ..term import Key, Surface
from .fight import ARROWS, METER, TRAINEE, Character, Fighter, Intent
from .versus import ONE, Cpu, VersusScene

#: What the dummy can do.
DUMMY = ("stand", "crouch", "block", "block low", "block after a hit", "block now and then", "fight back")
#: Frames after a combo ends before health comes back.
REFILL = 40


class TrainingScene(VersusScene):
    """Training against a dummy (see the module's notes for the keys).

    :param p1: you; ``p2`` the dummy (you again, in other colours, if not given)
    :param back: called when leaving, instead of quitting
    """

    rounds_shown = False

    def __init__(self, p1: Character = TRAINEE, p2: Character | None = None, mode: str | None = None,
                 stage=None, lanes: bool = False, back: Callable[[Any], Any] | None = None, sounds=None,
                 seed: int | None = None):
        super().__init__(p1, p2, level=4, rounds=1, seconds=None, mode=mode, back=back, sounds=sounds,
                         seed=seed, stage=stage, lanes=lanes)
        self.cpus = [None, None]                          # the dummy is ours to drive
        self.keys = (ONE, None)
        self.computer = Cpu(1, 4, seed)
        self.dummy = 0
        self.tech = False
        self.refill = True
        self.full_meter = True
        self.boxes = False
        self.recording: list[Intent] | None = None
        self.recorded: list[Intent] = []
        self.playing = -1                                 # where in the recording, or -1
        self.quiet = 0                                    # frames since anyone was hit or attacking
        self.guarding = 0                                 # frames left of blocking after a hit
        self.chance: tuple[int, bool] | None = None
        self.result = ""
        self.combo_text = ""
        self._dealt = 0
        self._watch: dict | None = None
        self.match.phase, self.match.frame = "fight", 0   # no calls: straight in

    # ------------------------------------------------------------------ keys
    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and not self.paused:
            k = str(ev)
            if k == "1":
                self.dummy = (self.dummy + 1) % len(DUMMY)
                return True
            if k == "2":
                self.tech = not self.tech
                return True
            if k == "3":
                self.refill = not self.refill
                return True
            if k == "4":
                self.full_meter = not self.full_meter
                return True
            if k == "b":
                self.boxes = not self.boxes
                return True
            if k in ("r", "R"):
                self.reset(corner=k == "R")
                return True
            if k == "7":
                self.record()
                return True
            if k == "8":
                self.play()
                return True
        return super().handle(ev)

    def reset(self, corner: bool = False) -> None:
        """Both back to the start: the middle, or the right-hand corner."""
        m = self.match
        a, b = m.fighters
        for f, x, facing in ((a, m.width / 2 - 40, 1), (b, m.width / 2 + 40, -1)):
            fresh = Fighter(f.character, x, facing)
            fresh.meter = f.meter
            f.__dict__.update(fresh.__dict__)
        if corner:
            b.x = m.width - b.character.push.w / 2
            a.x = b.x - 36
        m.fight.hitstop = 0
        self.combo_text = self.result = ""
        self._watch = None

    def record(self) -> None:
        """Start (or stop) recording the dummy, which you drive meanwhile."""
        if self.recording is None:
            self.recording, self.playing = [], -1
            self.keys = (None, ONE)
        else:
            self.recorded = self.recording
            self.recording = None
            self.keys = (ONE, None)

    def play(self) -> None:
        """Play the recording back, over and over (or stop)."""
        if self.recording is not None:
            self.record()
        self.playing = -1 if self.playing >= 0 or not self.recorded else 0

    # ----------------------------------------------------------------- intents
    def intent(self, i: int) -> Intent:
        if self.recording is not None:                    # you're the dummy for now
            if i == 0:
                return Intent()
            got = super().intent(1)
            self.recording.append(got)
            return got
        if i == 0:
            return super().intent(0)
        return self.dummy_intent()

    def dummy_intent(self) -> Intent:
        you, it = self.match.fighters
        if it.state == "grabbed":
            return Intent(button=it.character.throw_button if self.tech and it.frame >= 3 else None)
        if self.playing >= 0 and self.recorded:
            got = self.recorded[self.playing % len(self.recorded)]
            self.playing += 1
            return got
        how = DUMMY[self.dummy]
        if how == "fight back":
            return self.computer.intent(self.match.fight)
        back = -it.facing
        coming = you.state == "attack" and you.move is not None and you.move.hit
        low = coming and you.move.guard == "low"
        if how == "stand":
            return Intent()
        if how == "crouch":
            return Intent(crouch=True)
        if it.state == "blockstun":
            return Intent(dx=back, crouch=it.crouching)
        if not coming:
            return Intent(crouch=how == "block low")
        if how == "block":
            return Intent(dx=back, crouch=low)
        if how == "block low":
            return Intent(dx=back, crouch=True)
        if how == "block after a hit":
            return Intent(dx=back, crouch=low) if self.guarding else Intent()
        key = (id(you.move), you.clock - you.frame)       # now and then: one coin per attack
        if self.chance is None or self.chance[0] != key:
            self.chance = (key, self.rng.random() < 0.5)
        return Intent(dx=back, crouch=low) if self.chance[1] else Intent()

    # -------------------------------------------------------------------- time
    def step(self) -> list[tuple]:
        m = self.match
        you, it = m.fighters
        if self.full_meter:
            you.meter = METER
        events = super().step()
        if m.phase in ("ko", "time"):                     # nobody's knocked out in training
            m.phase, m.frame = "fight", 0
            for f in m.fighters:
                f.hp = max(f.hp, 1)
        self.announcer.clear()
        busy = any(f.state in ("attack", "hitstun", "blockstun", "air", "down", "grabbed") for f in m.fighters)
        self.quiet = 0 if busy else self.quiet + 1
        if self.refill and self.quiet == REFILL:
            for f in m.fighters:
                f.hp = f.character.hp
        if it.state in ("hitstun", "air", "down"):
            self.guarding = 45 if DUMMY[self.dummy] == "block after a hit" else 0
        elif self.guarding and it.state not in ("blockstun",):
            self.guarding -= 1
        for kind, *rest in events:
            if kind == "hit" and rest[0].attacker == 0:
                c = rest[0]
                self._dealt = (self._dealt + c.damage) if c.combo > 1 else c.damage
                self.combo_text = f"{c.combo} hit{'s' * (c.combo > 1)} · {self._dealt} damage"
            if kind in ("hit", "block") and rest[0].attacker == 0:
                self._watch = {"kind": kind, "move": rest[0].move, "you": None, "it": None}
            elif kind in ("grab", "tech", "throw"):
                self.result = {"grab": "grabbed…", "tech": "throw broken", "throw": "thrown"}[kind]
            elif kind == "whiff" and rest[0] == 0:
                self.result = f"{rest[1].name} missed"
            elif kind == "side":
                self.result = "sidestep"
        self._measure()
        return events

    def _measure(self) -> None:
        """After your move connects, who can act first: the advantage, played out."""
        w = self._watch
        if w is None or self.match.fight.hitstop:
            return
        you, it = self.match.fighters
        frame = self.match.fight.frame
        if w["you"] is None and you.actionable:
            w["you"] = frame
        if w["it"] is None and it.actionable:
            w["it"] = frame
        if w["you"] is not None and w["it"] is not None:
            m = w["move"]
            adv = w["it"] - w["you"]
            book = m.on_hit() if w["kind"] == "hit" else m.on_block()
            self.result = (f"{m.name} {'hit' if w['kind'] == 'hit' else 'blocked'}: {adv:+d}"
                           + (f" (the book says {book:+d})" if adv != book else ""))
            self._watch = None

    # -------------------------------------------------------------------- draw
    def draw_stage(self, c):
        px, ox, k = super().draw_stage(c)
        if self.boxes:
            for i, f in enumerate(self.match.fighters):
                for (x0, y0, x1, y1) in f.hurtboxes():
                    ax, ay = px(x0, y1 + f.z * 0.5)
                    bx, by = px(x1, y0 + f.z * 0.5)
                    c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), "#4ab0c8" if i == 0 else "#c870c0")
                for (x0, y0, x1, y1) in f.hitboxes():
                    ax, ay = px(x0, y1 + f.z * 0.5)
                    bx, by = px(x1, y0 + f.z * 0.5)
                    c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), "#ff4a3a")
                    if bx - ax > 2 and by - ay > 2:
                        c.rect(ax + 1, ay + 1, bx - ax - 2, by - ay - 2, "#ff4a3a")
        return px, ox, k

    def draw(self, s: Surface) -> None:
        super().draw(s)
        W, H = s.width, s.height
        s.text((W - 10) // 2, 1, " training ", "bold #10141c on #ffd27a")
        if self.combo_text:
            s.text(1, 4, self.combo_text, "bold #ffd27a")
        if self.result:
            s.text(1, 5, self.result[: W - 2], "#f0e0c0")
        self.draw_inputs(s, 1, 7, min(10, H - 12))
        state = [f"1 dummy: {DUMMY[self.dummy]}", f"2 throws: {'broken' if self.tech else 'taken'}",
                 f"3 health: {'back' if self.refill else 'stays'}", f"4 meter: {'full' if self.full_meter else 'earned'}",
                 f"b boxes: {'on' if self.boxes else 'off'}"]
        rec = "7 recording… 7 stops" if self.recording is not None else (
            "8 playing… 8 stops" if self.playing >= 0 else
            (f"7 record, 8 play ({len(self.recorded) / 60:.1f}s)" if self.recorded else "7 record"))
        state.append(rec)
        line = " · ".join(state)
        s.text(1, H - 2, line[: W - 2], "#a8a090")
        if self.recording is not None:
            s.text(W - 14, 4, " ● recording ", "bold #ffffff on #c03a2a")

    def draw_inputs(self, s: Surface, x: int, y: int, height: int) -> None:
        """Your inputs, newest first: each direction, button and frames held."""
        if height < 1:
            return
        runs: list[list] = []
        for _, direction, button, _ in self.match.fighters[0].inputs.frames:
            if runs and runs[-1][0] == direction and not button and not runs[-1][1]:
                runs[-1][2] += 1
            else:
                runs.append([direction, button, 1])
        for i, (direction, button, frames) in enumerate(reversed(runs[-height:])):
            s.text(x, y + i, f"{frames:>3} {ARROWS[direction]} {button or ''}", "bold #ffd27a" if button else "#a8a090")

    def hints(self) -> list[tuple[str, str]]:
        return [("arrows", "move"), ("z x c v", "attack"), ("r", "reset"), ("R", "corner"), ("esc", "pause")]


__all__ = ["DUMMY", "REFILL", "TrainingScene"]
