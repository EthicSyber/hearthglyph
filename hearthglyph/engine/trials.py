"""Combo trials: a list of combos to land on a dummy, one after another.

A :class:`Trial` is a name, the moves of a combo in order, and a hint. :class:`TrialsScene` is
training mode with the trials down the side: each move lights up as it lands as the next hit
of one combo; drop the combo and it starts again. Land the whole combo and the trial is
cleared; enter goes on to the next. ``[`` and ``]`` move between trials.

    hearthglyph trials [FIGHTER.json]
"""
from __future__ import annotations

import textwrap
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from ..errors import HearthValueError
from ..term import Key, Surface
from .fight import Character
from .training import TrainingScene


@dataclass(frozen=True)
class Trial:
    """A combo to land: its ``moves`` in order, and a ``hint`` on how."""
    name: str
    moves: tuple[str, ...]
    hint: str = ""

    def __post_init__(self):
        if not self.moves:
            raise HearthValueError(f"the trial {self.name!r} has no moves")


#: Trials for the sample fighters (they share their moves' names).
TRIALS = (
    Trial("First chain", ("jab", "kick"), "Jab, and press x while it connects."),
    Trial("Into a special", ("jab", "rush"), "Jab, then ↓↘→ z while it connects."),
    Trial("Kick, then rise", ("kick", "rising"), "Kick, then →↓↘ x as it hits."),
    Trial("Three in one", ("jab", "kick", "rush"), "Jab, kick, then ↓↘→ z: each as the last connects."),
    Trial("Heavy into the charge", ("heavy", "charge"), "Hold ← a moment first, then c, then → c as it hits."),
    Trial("Finish it", ("jab", "kick", "inferno"), "Jab, kick, then ↓↘→↓↘→ c with a full meter."),
)


def trials_for(character: Character, trials: Sequence[Trial] = TRIALS) -> list[Trial]:
    """The trials whose moves the fighter has."""
    return [t for t in trials if all(m in character.moves for m in t.moves)]


class TrialsScene(TrainingScene):
    """Training mode with combo trials (see the module's notes).

    :param trials: the trials (those the fighter can do, from :data:`TRIALS`, if not given)
    :param on_clear: called with the index of each trial when it's cleared
    """

    def __init__(self, p1: Character | None = None, trials: Sequence[Trial] | None = None, mode: str | None = None,
                 stage=None, back: Callable[[Any], Any] | None = None, sounds=None, seed: int | None = None,
                 on_clear: Callable[[int], Any] | None = None):
        kw = {"p1": p1} if p1 is not None else {}
        super().__init__(mode=mode, stage=stage, back=back, sounds=sounds, seed=seed, **kw)
        you = self.match.characters[0]
        self.trials = list(trials) if trials is not None else trials_for(you)
        if not self.trials:
            raise HearthValueError(f"{you.name} can't do any of the trials")
        self.index = 0
        self.progress = 0
        self.cleared: set[int] = set()
        self.on_clear = on_clear
        self.just_cleared = False

    @property
    def trial(self) -> Trial:
        return self.trials[self.index]

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and not self.paused:
            k = str(ev)
            if k in ("[", "]"):
                self.go(self.index + (1 if k == "]" else -1))
                return True
            if k == "enter" and self.just_cleared:
                self.go(self.index + 1)
                return True
        return super().handle(ev)

    def go(self, index: int) -> None:
        """To trial ``index`` (wrapping round), from its start."""
        self.index = index % len(self.trials)
        self.progress, self.just_cleared = 0, False
        self.reset()

    def step(self) -> list[tuple]:
        events = super().step()
        you, it = self.match.fighters
        for kind, *rest in events:
            if kind != "hit" or rest[0].attacker != 0 or self.just_cleared:
                continue
            c = rest[0]
            moves = self.trial.moves
            if self.progress < len(moves) and c.move.name == moves[self.progress] and c.combo == self.progress + 1:
                self.progress += 1
            elif c.move.name == moves[0] and c.combo == 1:
                self.progress = 1                         # a fresh start
            else:
                self.progress = 0
            if self.progress == len(moves):
                self.just_cleared = True
                self.cleared.add(self.index)
                self.result = "TRIAL CLEAR · enter for the next"
                self._play("fanfare")
                if self.on_clear is not None:
                    self.on_clear(self.index)
        if not self.just_cleared and self.progress and it.state not in ("hitstun", "air", "down") and \
                not (you.state == "attack" and you.connected):
            self.progress = 0                             # the combo was dropped
        return events

    def draw(self, s: Surface) -> None:
        super().draw(s)
        W = s.width
        t = self.trial
        x = max(1, W - 34)
        y = 4
        s.text(x, y, f"trial {self.index + 1}/{len(self.trials)}: {t.name}"[: W - x - 1], "bold #ffd27a")
        for i, move in enumerate(t.moves):
            done = i < self.progress
            mark = "✓" if done else ("›" if i == self.progress else "·")
            s.text(x, y + 1 + i, f"{mark} {move}", "bold #5ad06a" if done else ("#f0e0c0" if i == self.progress
                                                                                  else "#a8a090"))
        row = y + 2 + len(t.moves)
        for line in textwrap.wrap(t.hint, max(10, W - x - 1)):
            s.text(x, row, line, "#a8a090")
            row += 1
        if self.just_cleared:
            s.text(x, row + 1, " CLEAR ", "bold #10141c on #5ad06a")
        s.text(x, row + 2, f"{len(self.cleared)} of {len(self.trials)} cleared", "#a8a090")

    def hints(self) -> list[tuple[str, str]]:
        return [("arrows", "move"), ("z x c v", "attack"), ("[ ]", "trial"), ("r", "reset"), ("esc", "pause")]


def trials(roster: Sequence[Character] | None = None, stats=None, sounds=None, mode: str | None = None,
           seed: int | None = None, back: Callable[[], Any] | None = None, stage=None):
    """Combo trials from the start: choose a fighter, then their trials (cleared ones kept in
    ``stats``, a :class:`~hearthglyph.engine.settings.Stats`, as ``<fighter>-<number>``)."""
    from .roster import ROSTER
    from .select import SelectScene
    roster = list(roster) if roster else list(ROSTER)

    def start(you: Character, _p2, _stage) -> None:
        key = you.name.lower()

        def cleared(i: int) -> None:
            if stats is not None:
                stats.set(f"{key}-{i + 1}", 1)
        scene = TrialsScene(you, mode=mode, sounds=sounds, seed=seed, on_clear=cleared, stage=stage,
                            back=lambda _w: (select.app.pop(scene), select.after()))
        if stats is not None:
            scene.cleared = {i for i in range(len(scene.trials)) if stats.get(f"{key}-{i + 1}")}
        select.app.push(scene)
    select = SelectScene(roster, solo=True, mode=mode, start=start, back=back, sounds=sounds, seed=seed)
    return select


__all__ = ["TRIALS", "Trial", "TrialsScene", "trials", "trials_for"]
