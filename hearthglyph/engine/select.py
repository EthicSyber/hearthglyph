"""Character select: portraits in a grid, a costume each, then a stage, then the fight.

:class:`SelectScene` shows a roster as portraits. Against the computer you choose your fighter,
then who you'll face; with two players each chooses with their own keys. A fighter chosen twice
comes out in its next costume. Then a stage, and the fight; when it's over you're back here to
choose again.

One player: arrows move, ``z`` chooses, ``x`` goes back, ``c`` changes costume, ``v`` picks at
random. Two players: the left uses ``a`` ``d`` ``w`` ``s`` and ``f`` ``g`` ``h`` ``t`` (choose,
back, costume, random), the right the arrows and ``j`` ``k`` ``l`` ``i``.

    hearthglyph fight [FIGHTER.json ...] [--two] [--level N] [--lanes]
"""
from __future__ import annotations

import random
from dataclasses import replace
from typing import Any, Callable, Sequence

from ..errors import HearthValueError
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.words import tr
from .fight import Character
from .roster import ROSTER, portrait
from .stage import STAGES, Stage
from .versus import ONE, TWO, VersusScene

#: What each button does here (in the order of a player's four buttons).
ACTIONS = ("choose", "back", "costume", "random")


class SelectScene(Scene):
    """Choose fighters, costumes and a stage, then fight.

    :param roster: the fighters to choose from (the sample roster if not given)
    :param two: two players; otherwise you against the computer at ``level``
    :param stages: stages to choose from (the built-in ones if not given)
    :param start: called with ``(p1, p2, stage)`` (fighters already in their costumes) instead of
        starting a :class:`VersusScene`
    :param replays: a folder for the fights' replays (see :class:`VersusScene`)
    :param solo: choose only your own fighter: ``start`` is called with ``(p1, None, None)`` (for
        an arcade ladder, which picks the rest)
    :param back: called when leaving from the first choice, instead of quitting
    """
    animated = True

    def __init__(self, roster: Sequence[Character] | None = None, two: bool = False, level: int = 3,
                 stages: Sequence[Stage] | None = None, lanes: bool = False, mode: str | None = None,
                 start: Callable[[Character, Character, Stage], Any] | None = None,
                 back: Callable[[], Any] | None = None, sounds=None, seed: int | None = None,
                 solo: bool = False, replays=None):
        self.roster = list(roster) if roster else list(ROSTER)
        if not self.roster:
            raise HearthValueError("a roster needs at least one fighter")
        self.stages = list(stages) if stages else [s.copy() for s in STAGES.values()]
        self.two, self.level, self.lanes, self.solo, self.replays = two, level, lanes, solo, replays
        self.mode = mode or pixel_mode()
        self.start_fight, self.back, self.sounds = start, back, sounds
        self.rng = random.Random(seed)
        self.reset()
        self.clock = 0.0
        self._portraits = [portrait(c) for c in self.roster]

    def reset(self) -> None:
        """Back to the first choice."""
        n = len(self.roster)
        self.cursor = [0, min(1, n - 1)]
        self.costume = [0, 0]
        self.chosen = [False, False]
        self.picking = 0                                  # against the computer: whose turn
        self.stage_i = 0
        self.on_stage = False                             # choosing the stage now

    # ------------------------------------------------------------------ keys
    def keys_for(self, side: int) -> dict:
        return TWO[side] if self.two else ONE

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("escape", "q") and not any(self.chosen) and not self.on_stage:
            self.leave()
            return True
        sides = (0, 1) if self.two else (self.picking,)
        for side in sides:
            keys = self.keys_for(side)
            if self.on_stage and side == 0 or self.on_stage and not self.two:
                if k in (keys["left"], keys["right"]):
                    self.stage_i = (self.stage_i + (1 if k == keys["right"] else -1)) % len(self.stages)
                    self._play("blip")
                    return True
                if k == keys["buttons"][0] or k == "enter":
                    self.go()
                    return True
                if k == keys["buttons"][1] or k == "escape":
                    self.on_stage = False
                    self.chosen = [True, False] if not self.two else [False, False]
                    self.picking = 1 if not self.two else 0
                    self.chosen[self.picking] = False
                    return True
                continue
            if k in (keys["left"], keys["right"], keys["up"], keys["down"]):
                self.move(side, k, keys)
                return True
            if k in keys["buttons"] or (k == "enter" and not self.two):
                action = "choose" if k == "enter" else ACTIONS[keys["buttons"].index(k)]
                self.act(side, action)
                return True
        if k == "escape":
            self.undo()
            return True
        return False

    def columns(self) -> int:
        return max(1, min(len(self.roster), 6))

    def move(self, side: int, k: str, keys: dict) -> None:
        if self.chosen[side]:
            return
        n, cols = len(self.roster), self.columns()
        i = self.cursor[side]
        if k == keys["left"]:
            i = (i - 1) % n
        elif k == keys["right"]:
            i = (i + 1) % n
        elif k == keys["up"]:
            i = (i - cols) % n
        else:
            i = (i + cols) % n
        if i != self.cursor[side]:
            self.cursor[side], self.costume[side] = i, 0
            self._play("blip")

    def act(self, side: int, action: str) -> None:
        if action == "back":
            self.undo(side)
            return
        if self.chosen[side]:
            return
        if action == "costume":
            self.costume[side] = (self.costume[side] + 1) % (1 + len(self.costumes(side)))
            self._play("blip")
        elif action == "random":
            self.cursor[side] = self.rng.randrange(len(self.roster))
            self.costume[side] = 0
            self.act(side, "choose")
        elif action == "choose":
            self.chosen[side] = True
            self._play("select")
            if self.solo and side == 0:
                if self.start_fight is not None:
                    self.start_fight(self.dressed(0), None, None)
                return
            if not self.two and side == 0:
                self.picking = 1                          # now who you'll face
            if all(self.chosen):
                self._clash()
                self.on_stage = True

    def undo(self, side: int | None = None) -> None:
        """Take back a choice (``side``'s, or the last one made)."""
        if self.on_stage:
            self.on_stage = False
        side = side if side is not None else (1 if self.chosen[1] else 0)
        if not self.two and side == 0 and self.chosen[1]:
            side = 1
        if self.chosen[side]:
            self.chosen[side] = False
            if not self.two:
                self.picking = side
        elif not self.two and side == 1 and self.chosen[0]:
            self.chosen[0] = False
            self.picking = 0

    def fighter(self, side: int) -> Character | None:
        """The fighter ``side`` is on (None: not known here yet, which only happens online)."""
        return self.roster[self.cursor[side]]

    def costumes(self, side: int) -> list[str]:
        """The names of that fighter's costumes, besides its own colours."""
        ch = self.fighter(side)
        return list(ch.art.costumes) if ch is not None and ch.art is not None else []

    def _clash(self) -> None:
        """The same fighter in the same costume: the second one in its next."""
        if self.cursor[0] == self.cursor[1] and self.costume[0] == self.costume[1]:
            self.costume[1] = (self.costume[1] + 1) % (1 + len(self.costumes(1)))

    def dressed(self, side: int) -> Character | None:
        """The fighter chosen on ``side`` in the costume chosen."""
        ch = self.fighter(side)
        names = self.costumes(side)
        c = self.costume[side]
        if ch is None or ch.art is None or c == 0 or c > len(names):
            return ch
        return replace(ch, art=ch.art.costume(names[c - 1]))

    def go(self) -> None:
        """Start the fight (or hand the choices to ``start``)."""
        p1, p2, stage = self.dressed(0), self.dressed(1), self.stages[self.stage_i]
        self._play("select")
        if self.start_fight is not None:
            self.start_fight(p1, p2, stage)
            return
        scene = VersusScene(p1, p2, level=None if self.two else self.level, stage=stage, lanes=self.lanes,
                            mode=self.mode, sounds=self.sounds, back=lambda winner: self.after(scene),
                            replays=self.replays)
        self.app.push(scene)

    def after(self, scene: Scene | None = None) -> None:
        """Back from a fight: choose again (the fighters kept, to change or confirm)."""
        if scene is not None:
            self.app.pop(scene)
        self.chosen = [False, False]
        self.picking, self.on_stage = 0, False

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.quit()

    def _play(self, name: str) -> None:
        if self.sounds is not None:
            try:
                self.sounds.play(name)
            except Exception:                              # never worth stopping for
                pass

    def update(self, dt: float) -> None:
        self.clock += min(dt, 0.1)

    # ----------------------------------------------------------------- draw
    def heading(self) -> str:
        """The line along the top."""
        if self.on_stage:
            return tr("CHOOSE THE STAGE")
        return tr("CHOOSE YOUR FIGHTER") if self.picking == 0 or self.two else tr("CHOOSE WHO YOU FACE")

    def label(self, side: int) -> str:
        """Whose side it is, and the fighter they're on."""
        return f"{'P1' if side == 0 else 'P2' if self.two else 'CPU'} {self.fighter(side).name.upper()}"

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        rows = max(8, H - 3)
        c = PixelCanvas.for_cells(W, rows, self.mode, fill="#0c0a14")
        self._k = (c.width / W, c.height / rows)          # canvas pixels a cell, across and down
        for y in range(c.height):                          # a dim glow behind
            c.line(0, y, c.width - 1, y, "#140c1c" if y % 4 else "#120a18")
        side_w = max(14, W // 4)
        self.draw_fighter(c, 0, 0, side_w, rows)
        if not self.solo:
            self.draw_fighter(c, 1, W - side_w, side_w, rows)
        grid = self.draw_grid(c, side_w + 2, 3, W - 2 * side_w - 4, rows)
        if self.on_stage:
            self.draw_stage_preview(c, side_w + 2, grid + 1, W - 2 * side_w - 4, rows - grid - 2)
        c.draw(s, 0, 1)
        title = self.heading()
        s.text(0, 0, " " * W, "on #10141c")
        s.text((W - len(title)) // 2, 0, title, "bold #ffd27a on #10141c")
        for side in ((0,) if self.solo else (0, 1)):
            ch = self.fighter(side)
            x = 1 if side == 0 else W - side_w
            s.text(x, 2, self.label(side)[:side_w - 1], "bold #f0e0c0" if self.chosen[side] else "#c8c0b0")
            if ch is not None:
                names = ["default", *self.costumes(side)]
                s.text(x, 3, f"costume: {names[self.costume[side] % len(names)]}"[:side_w - 1], "#a8a090")
                s.text(x, 4, f"health {ch.hp} · walk {ch.walk:g}"[:side_w - 1], "#a8a090")
            if self.chosen[side]:
                s.text(x, 5, "READY", "bold #10141c on #5ad06a")
        if self.on_stage:
            st = self.stages[self.stage_i]
            name = f"◀ {st.name} ▶"
            s.text((W - len(name)) // 2, H - 3, name, "bold #ffd27a")
        key_hints(s, H - 1, self.hints(), 1)

    def hints(self) -> list[tuple[str, str]]:
        if self.two:
            return [("a d w s / arrows", "move"), ("f / j", "choose"), ("g / k", "back"), ("h / l", "costume"),
                    ("t / i", "random"), ("esc", "leave")]
        if self.on_stage:
            return [("← →", "stage"), ("z", "fight"), ("x", "back")]
        return [("arrows", "move"), ("z", "choose"), ("x", "back"), ("c", "costume"), ("v", "random"), ("esc", "leave")]

    def draw_fighter(self, c: PixelCanvas, side: int, x: int, width: int, rows: int) -> None:
        """The fighter on ``side``, big, standing (facing the middle), in cells ``x`` to
        ``x + width``."""
        ch = self.dressed(side)
        art = ch.art if ch is not None else None
        frame = art.pose_for("idle", int(self.clock * 60)) if art is not None else None
        if frame is None:
            return
        if side == 1:
            frame = [r[::-1] for r in frame]
        kx, _ = self._k
        left, box_w = int(x * kx), int(width * kx)
        h = int(c.height * 0.78)
        w = int(h * len(frame[0]) / len(frame) * c.aspect)      # (canvas pixels are aspect times taller)
        if w > box_w:
            w, h = box_w, int(box_w * len(frame) / len(frame[0]) / c.aspect)
        c.blit_scaled(left + (box_w - w) // 2, c.height - h - 1, frame, art.palette, w, h)

    def draw_grid(self, c: PixelCanvas, x: int, y: int, width: int, rows: int) -> int:
        """The portraits, from cell ``x``, row ``y``; returns the row below them."""
        kx, ky = self._k
        cols = self.columns()
        cell = max(6, min(12, width // cols))
        cell_rows = max(3, round((cell - 1) * kx / c.aspect / ky))     # square portraits
        for i, ch in enumerate(self.roster):
            gx = x + (i % cols) * cell
            gy = y + (i // cols) * (cell_rows + 1)
            left, top = int(gx * kx), int(gy * ky)
            w, h = int((cell - 1) * kx), int(cell_rows * ky)
            c.rect(left, top, w, h, "#2a2030", fill=True)
            pic = self._portraits[i]
            if pic is not None and ch.art is not None:
                c.blit_scaled(left + 1, top + 1, pic, ch.art.palette, max(1, w - 2), max(1, h - 2))
            for side, colour in ((0, "#4ab0ff"), (1, "#ff5a5a")):
                if self.cursor[side] == i and (self.two or side == self.picking or self.chosen[side]):
                    c.rect(left - side, top - side, w + 2 * side, h + 2 * side, colour)
        return y + ((len(self.roster) - 1) // cols + 1) * (cell_rows + 1)

    def draw_stage_preview(self, c: PixelCanvas, x: int, y: int, width: int, rows: int) -> None:
        """The stage being chosen, small, in cells from ``x``, row ``y``."""
        if rows < 3 or width < 8:
            return
        kx, ky = self._k
        sub = PixelCanvas(max(1, int(width * kx)), max(1, int(rows * ky)), mode=self.mode)
        self.stages[self.stage_i].draw(sub, 60, sub.width / 200, sub.height - 3, self.clock)
        c.canvas(sub, int(x * kx), int(y * ky))


__all__ = ["ACTIONS", "SelectScene"]
