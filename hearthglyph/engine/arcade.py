"""An arcade ladder: one opponent after another, a boss at the top, and an ending.

:class:`Ladder` is the plan: each :class:`Rung` an opponent, a stage and how well the computer
plays. :func:`ladder` makes one from a roster: everyone else in a shuffled order, the computer
getting better each fight, then the boss. :class:`ArcadeScene` plays it: a face-off before each
fight, the fight, a score for it (a win, the health you kept, the time left, a perfect round),
a choice to carry on after a loss (each continue costs half your score), and when the boss is
beaten, your fighter's ending typed out and your score kept as a best.

    hearthglyph arcade [--level N] [--lanes]
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from ..errors import HearthValueError
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.textfx import EffectText
from .fight import Character
from .roster import BOSS, ROSTER, portrait
from .stage import STAGES, Stage
from .versus import VersusScene


@dataclass
class Rung:
    """One fight on the ladder: who, where, and the computer's level."""
    opponent: Character
    stage: Stage
    level: int = 4
    boss: bool = False


@dataclass
class Ladder:
    """The fights, in order, and the endings (by fighter name, ``"*"`` for anyone else)."""
    rungs: list[Rung]
    endings: Mapping[str, str]

    def ending(self, name: str) -> str:
        return self.endings.get(name) or self.endings.get("*") or f"{name} stands alone at the top."


#: The sample roster's endings (effect markup: see :mod:`hearthglyph.term.textfx`).
ENDINGS = {
    "Trainee": "The Warden falls, and the cinders settle. The Trainee bows to the empty hall, "
               "[pause=0.5]then goes back to the start of the road. [wave]There is always more to learn.[/wave]",
    "Swift": "Swift is already gone before the Warden hits the floor. [pause=0.4]Somewhere along the "
             "Dusk Road, a [shine]new record[/shine] is scratched into a milestone.",
    "Bulwark": "Bulwark lifts the Warden's belt, [pause=0.3]weighs it, and sets it down again. "
               "[pause=0.5]\"Too light,\" Bulwark says, and walks out into the [glow]snow[/glow].",
    "*": "The Warden falls. [pause=0.5]The hall is quiet, and the lamps burn on.",
}


def ladder(you: Character, roster: Sequence[Character] | None = None, boss: Character | None = BOSS,
           stages: Sequence[Stage] | None = None, start: int = 1, top: int = 5, seed: int | None = None,
           endings: Mapping[str, str] | None = None) -> Ladder:
    """A ladder for ``you``: everyone else in ``roster`` (shuffled), the computer's level rising
    from ``start`` to ``top``, then the ``boss`` at ``top + 1`` (no boss: none). Stages go in
    turn from ``stages``.

    :raises HearthValueError: nobody to fight
    """
    rng = random.Random(seed)
    roster = list(roster) if roster is not None else list(ROSTER)
    others = [c for c in roster if c.name != you.name] or [c for c in roster]
    rng.shuffle(others)
    stages = list(stages) if stages else [s.copy() for s in STAGES.values()]
    if not others and boss is None:
        raise HearthValueError("a ladder needs someone to fight")
    rungs = []
    for i, c in enumerate(others):
        level = start + round((top - start) * i / max(1, len(others) - 1)) if len(others) > 1 else start
        rungs.append(Rung(c, stages[i % len(stages)], max(1, min(8, level))))
    if boss is not None:
        rungs.append(Rung(boss, stages[len(rungs) % len(stages)], max(1, min(8, top + 1)), boss=True))
    return Ladder(rungs, dict(ENDINGS if endings is None else endings))


def score(won: bool, hp: int, max_hp: int, seconds_left: int | None, perfect: bool) -> int:
    """Points for one fight: 1000 for a win, up to 1000 for health kept, 20 a second left on the
    timer, 5000 for winning without being touched."""
    if not won:
        return 0
    return 1000 + round(1000 * max(0, hp) / max_hp) + 20 * (seconds_left or 0) + (5000 if perfect else 0)


class ArcadeScene(Scene):
    """Play a :class:`Ladder` as ``you``.

    :param stats: a :class:`~hearthglyph.engine.settings.Stats` to keep best scores in (as
        ``best-<fighter>``), or None
    :param back: called with the final score when leaving, instead of quitting
    """
    animated = True

    def __init__(self, you: Character, plan: Ladder | None = None, lanes: bool = False, mode: str | None = None,
                 stats=None, back: Callable[[int], Any] | None = None, sounds=None, seed: int | None = None):
        self.you = you
        self.plan = plan if plan is not None else ladder(you, seed=seed)
        if not self.plan.rungs:
            raise HearthValueError("the ladder has no fights")
        self.lanes, self.mode = lanes, mode or pixel_mode()
        self.stats, self.back, self.sounds, self.seed = stats, back, sounds, seed
        self.rung = 0
        self.total = 0
        self.continues = 0
        self.last = 0                                     # the last fight's points
        self.state = "vs"                                 # vs, fight, won, continue, ending, over
        self.clock = 0.0
        self.best = False
        self.text: EffectText | None = None
        self.fight: VersusScene | None = None

    # -------------------------------------------------------------- the flow
    @property
    def current(self) -> Rung:
        return self.plan.rungs[min(self.rung, len(self.plan.rungs) - 1)]

    def start_fight(self) -> None:
        r = self.current
        self.state = "fight"
        self.fight = VersusScene(self.you, r.opponent, level=r.level, stage=r.stage, lanes=self.lanes,
                                 mode=self.mode, sounds=self.sounds, back=self.finished,
                                 seed=None if self.seed is None else self.seed + self.rung)
        self.app.push(self.fight)

    def finished(self, winner: int | None) -> None:
        """Back from a fight (or out of it: leaving a fight early counts as a loss)."""
        scene = self.fight
        self.app.pop(scene)
        m = scene.match
        won = winner == 0 and m.over
        you = m.fighters[0]
        perfect = won and you.hp == you.character.hp
        self.last = score(won, you.hp, you.character.hp, m.time_left, perfect)
        self.total += self.last
        self.clock = 0.0
        if not won:
            self.state = "continue"
        elif self.rung + 1 >= len(self.plan.rungs):
            self.state = "ending"
            self.text = EffectText(self.plan.ending(self.you.name), cps=28, base="#f0e0c0")
            if self.stats is not None:
                self.best = self.stats.most(f"best-{self.you.name.lower()}", self.total)
                self.stats.add("cleared")
            self._play("victory")
        else:
            self.state = "won"

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        go = k in ("enter", "z", "space")
        if self.state == "vs" and go:
            self.start_fight()
        elif self.state == "won" and go:
            self.rung += 1
            self.state, self.clock = "vs", 0.0
        elif self.state == "continue":
            if go:                                        # carry on, for half your score
                self.continues += 1
                self.total //= 2
                self.state, self.clock = "vs", 0.0
            elif k in ("escape", "q", "x"):
                self.state = "over"
        elif self.state == "ending":
            if self.text is not None and not self.text.done:
                self.text.skip()
            elif go or k in ("escape", "q"):
                self.state = "over"
        elif self.state == "over" and (go or k in ("escape", "q")):
            self.leave()
        elif k in ("escape", "q") and self.state in ("vs", "won"):
            self.state = "over"
        else:
            return False
        return True

    def leave(self) -> None:
        if self.back is not None:
            self.back(self.total)
        else:
            self.app.quit()

    def _play(self, name: str) -> None:
        if self.sounds is not None:
            try:
                self.sounds.play(name)
            except Exception:                              # never worth stopping for
                pass

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.clock += dt
        if self.text is not None:
            self.text.update(dt)

    # ----------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.text(0, 0, " " * W, "on #10141c")
        n = len(self.plan.rungs)
        s.text(1, 0, f"ARCADE · {self.you.name.upper()} · fight {min(self.rung + 1, n)} of {n}"[: W - 2],
               "bold #ffd27a on #10141c")
        sc = f"score {self.total:,}"
        s.text(W - len(sc) - 1, 0, sc, "bold #f0e0c0 on #10141c")
        self.draw_ladder(s, 1, 2, H - 4)
        x0 = 22 if W >= 70 else 1
        if self.state in ("vs", "won", "continue", "fight"):
            self.draw_faceoff(s, x0, 2, W - x0 - 1, H - 4)
        if self.state == "won":
            self.message(s, x0, H - 4, W - x0, f"YOU WIN · +{self.last:,}", "enter: on to the next fight")
        elif self.state == "continue":
            self.message(s, x0, H - 4, W - x0, "CONTINUE?", "enter: try again (half your score) · esc: give up")
        elif self.state == "vs":
            r = self.current
            what = "THE BOSS" if r.boss else f"level {r.level}"
            self.message(s, x0, H - 4, W - x0, f"{r.opponent.name.upper()} · {r.stage.name} · {what}", "enter: fight")
        elif self.state == "ending":
            s.text(x0, 2, "ENDING", "bold #ffd27a")
            if self.text is not None:
                self.text.draw(s, x0, 4, width=max(10, W - x0 - 2))
            if self.text is not None and self.text.done:
                line = f"final score {self.total:,}" + ("  ·  a new best!" if self.best else "") + \
                       (f"  ·  {self.continues} continue{'s' * (self.continues != 1)}" if self.continues else "")
                s.text(x0, H - 4, line[: W - x0 - 1], "bold #f0e0c0")
        elif self.state == "over":
            self.message(s, x0, H // 2, W - x0, "GAME OVER" if self.rung < n - 1 or self.text is None else "THE END",
                         f"final score {self.total:,} · enter")
        key_hints(s, H - 1, [("enter", "go on"), ("esc", "leave")], 1)

    def message(self, s: Surface, x: int, y: int, width: int, big: str, small: str) -> None:
        s.text(x + max(0, (width - len(big)) // 2), y, big[:width], "bold #ffd27a")
        s.text(x + max(0, (width - len(small)) // 2), y + 1, small[:width], "#a8a090")

    def draw_ladder(self, s: Surface, x: int, y: int, height: int) -> None:
        """The rungs, top (the boss) to bottom, with where you are."""
        rungs = self.plan.rungs
        for i, r in enumerate(reversed(rungs)):
            j = len(rungs) - 1 - i
            if i * 2 >= height:
                break
            here = j == self.rung
            done = j < self.rung or (j == self.rung and self.state in ("won", "ending", "over") and self.last)
            mark = "▶" if here and not done else ("✓" if done else "·")
            style = "bold #ffd27a" if here else ("#5ad06a" if done else "#a8a090")
            s.text(x, y + i * 2, f"{mark} {r.opponent.name}"[:19], style)
            if r.boss:
                s.text(x + 2, y + i * 2 + 1, "the boss", "#c86a4a")

    def draw_faceoff(self, s: Surface, x: int, y: int, width: int, rows: int) -> None:
        """You and them facing each other, VS between."""
        if width < 20 or rows < 6:
            return
        c = PixelCanvas.for_cells(width, rows - 3, self.mode, fill="#0c0a14")
        for i, ch in enumerate((self.you, self.current.opponent)):
            pic = portrait(ch, 22)
            if pic is None:
                continue
            if i == 1:
                pic = [r[::-1] for r in pic]
            size_w = int(min(c.width * 0.36, c.height * 0.85 * c.aspect))   # square on screen
            size_h = int(size_w / c.aspect)
            slide = max(0.0, 1 - self.clock * 3) if self.state == "vs" else 0.0
            off = int(slide * c.width / 2)
            left = (c.width // 4 - size_w // 2 - off) if i == 0 else (3 * c.width // 4 - size_w // 2 + off)
            c.blit_scaled(left, (c.height - size_h) // 2, pic, ch.art.palette, size_w, size_h)
        c.draw(s, x, y)
        vs = "V S"
        s.text(x + (width - len(vs)) // 2, y + (rows - 3) // 2, vs, "bold #ff7a3a")
        s.text(x + width // 4 - len(self.you.name) // 2, y + rows - 3, self.you.name.upper(), "bold #f0e0c0")
        opp = self.current.opponent.name.upper()
        s.text(x + 3 * width // 4 - len(opp) // 2, y + rows - 3, opp, "bold #f0e0c0")


def arcade(roster: Sequence[Character] | None = None, lanes: bool = False, start: int = 1, top: int = 5,
           stats=None, sounds=None, mode: str | None = None, seed: int | None = None,
           back: Callable[[], Any] | None = None, boss: Character | None = BOSS,
           stages: Sequence[Stage] | None = None, endings: Mapping[str, str] | None = None) -> Scene:
    """Arcade mode from the start: choose your fighter (a :class:`~hearthglyph.engine.select.
    SelectScene`), then climb a :func:`ladder` of the rest of ``roster``, levels ``start`` to
    ``top`` and the ``boss``, on ``stages``, with ``endings`` (see :func:`ladder`); back to
    choosing when it's over."""
    from .select import SelectScene
    roster = list(roster) if roster else list(ROSTER)

    def climb(you: Character, _p2, _stage) -> None:
        plan = ladder(you, roster, boss=boss, stages=stages, start=start, top=top, seed=seed, endings=endings)
        scene = ArcadeScene(you, plan, lanes=lanes, mode=mode, stats=stats, sounds=sounds, seed=seed,
                            back=lambda _score: (select.app.pop(scene), select.after()))
        select.app.push(scene)
    select = SelectScene(roster, solo=True, mode=mode, start=climb, back=back, sounds=sounds, seed=seed)
    return select


__all__ = ["ArcadeScene", "ENDINGS", "Ladder", "Rung", "arcade", "ladder", "score"]
