"""The frame-data lab: two fighters as their boxes, a move at a time, with every frame shown.

You are on the left; the dummy on the right stands, crouches, or guards. Attack, and the strips
underneath show each fighter frame by frame, the way training modes do: startup, active,
recovery, hitstun, blockstun, down. After each exchange it says who could act first and by how
many frames (the advantage), worked out by playing it, beside the move's own numbers.

    hearthglyph frames

1-5 attack · ←→ walk · d the dummy's guard · space pause · . one frame (paused) · b boxes ·
r reset · q quits.
"""
from __future__ import annotations

from ..engine.fight import FPS, TRAINEE, Character, Fight, Fighter, Intent
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode

DUMMY = ("stand", "crouch", "guard standing", "guard crouching", "guard everything")
STAGE = 180.0
COLOURS = {"startup": "#3fae5a", "active": "#e0443a", "recovery": "#3a78d8", "hitstun": "#e8c040",
           "blockstun": "#a070e0", "down": "#8a5a3a", "idle": "#2a2e38", "walk": "#2a2e38", "crouch": "#343846",
           "freeze": "#f0f0f0"}
LETTERS = {"startup": "s", "active": "A", "recovery": "r", "hitstun": "h", "blockstun": "b", "down": "d"}
HISTORY = 72


class FramesScene(Scene):
    """The lab."""
    animated = True
    key_releases = True
    key_latch = 0.4                    # without key releases, walking stops soon after you attack
    GLOW = 6                           # frames a hit box stays drawn after it's gone (it may be out for 2)

    def __init__(self, character: Character = TRAINEE, mode: str | None = None):
        self.character = character
        self.moves = list(character.moves)
        self.mode = mode or pixel_mode()
        self.dummy = 0
        self.paused = False
        self.boxes = True
        self.reset()

    def reset(self) -> None:
        """Both back to the middle, the strips cleared."""
        self.fight = Fight(Fighter(self.character, STAGE / 2 - 15), Fighter(self.character, STAGE / 2 + 15),
                           width=STAGE)
        self.strips: list[list[str]] = [[], []]
        self.queued: str | None = None
        self.clock = 0.0
        self.result = ""
        self.last_move = None
        self._watch: dict | None = None
        self.glow: list[list] = [[], []]           # recent hit boxes, with frames left to show

    # -------------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(self.moves):
            self.queued = self.moves[int(k) - 1]
            if self.paused:
                self.step()
        elif k == "d":
            self.dummy = (self.dummy + 1) % len(DUMMY)
        elif k == "space":
            self.paused = not self.paused
        elif k == "." and self.paused:
            self.step()
        elif k == "b":
            self.boxes = not self.boxes
        elif k == "r":
            self.reset()
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("left", "right"):
            pass                                                 # read as held keys
        else:
            return False
        return True

    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    def dummy_intent(self) -> Intent:
        """What the dummy does this frame."""
        you, it = self.fight.fighters
        back = 1 if it.facing < 0 else -1
        how = DUMMY[self.dummy]
        coming = you.state == "attack"                       # it guards when an attack comes, else stays put
        if how.startswith("guard") and not coming:
            return Intent(crouch=how == "guard crouching")
        if how == "stand":
            return Intent()
        if how == "crouch":
            return Intent(crouch=True)
        if how == "guard standing":
            return Intent(dx=back)
        if how == "guard crouching":
            return Intent(dx=back, crouch=True)
        low = you.state == "attack" and you.move is not None and you.move.guard == "low"
        return Intent(dx=back, crouch=low)

    # --------------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        if self.paused:
            return
        self.clock += min(dt, 0.1)
        while self.clock >= 1 / FPS:
            self.clock -= 1 / FPS
            self.step()

    def step(self) -> None:
        """One frame."""
        dx = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        mine = Intent(dx=dx, attack=self.queued)
        self.queued = None
        fight = self.fight
        frozen = fight.hitstop > 0
        events = fight.step(mine, self.dummy_intent())
        for i, f in enumerate(fight.fighters):
            if frozen:
                code = "freeze"
            elif f.state == "attack":
                code = f.phase or "idle"
            else:
                code = f.state
            self.strips[i].append(code)
            del self.strips[i][:-HISTORY]
        for i, f in enumerate(fight.fighters):          # keep this frame's hit boxes in view for a moment
            self.glow[i] = [[box, left - 1, hit] for box, left, hit in self.glow[i] if left > 1]
            if f.phase == "active" and f.move is not None:
                self.glow[i] = [[b.at(f.x, f.y, f.facing), self.GLOW, f.connected] for b in f.move.hit]
        for kind, *rest in events:
            if kind in ("hit", "block"):
                c = rest[0]
                self.last_move = c.move
                self._watch = {"kind": kind, "move": c.move, "from": None, "you": None, "it": None}
        self._measure()

    def _measure(self) -> None:
        """After a hit or block, see who can act first: that's the advantage, played out."""
        w = self._watch
        if w is None or self.fight.hitstop:
            return
        you, it = self.fight.fighters
        w["from"] = w["from"] if w["from"] is not None else self.fight.frame
        if w["you"] is None and you.actionable:
            w["you"] = self.fight.frame
        if w["it"] is None and it.actionable:
            w["it"] = self.fight.frame
        if w["you"] is not None and w["it"] is not None:
            adv = w["it"] - w["you"]
            m = w["move"]
            book = m.on_hit() if w["kind"] == "hit" else m.on_block()
            self.result = f"{m.name} {'hit' if w['kind'] == 'hit' else 'blocked'}: {adv:+d} (the book says {book:+d})"
            self._watch = None

    # --------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        side = 30 if W >= 80 else 0
        s.text(0, 0, " " * W, "on #10141c")
        s.text(1, 0, f"Frame data · {self.character.name} · dummy: {DUMMY[self.dummy]}"
               + (" · paused" if self.paused else ""), "#e0d0b0 on #10141c")
        rows = max(4, H - 7)
        c = PixelCanvas.for_cells(W - side, rows, self.mode, fill="#0c0e14")
        self.draw_stage(c)
        c.draw(s, 0, 1)
        self.draw_strips(s, 0, 1 + rows, W - side)
        if self.result:
            s.text(1, H - 2, self.result[: W - side - 2], "bold #f0e0c0")
        if side:
            self.draw_moves(s, W - side + 1, 1, side - 2)
        key_hints(s, H - 1, [("1-5", "attack"), ("←→", "walk"), ("d", "dummy"), ("space", "pause"),
                             (".", "a frame"), ("b", "boxes"), ("r", "reset"), ("q", "quit")], 1)

    def draw_stage(self, c: PixelCanvas) -> None:
        k = c.width / STAGE
        floor = c.height - 3

        def px(x: float, y: float) -> tuple[int, int]:
            return int(x * k), int(floor - y * k / c.aspect)
        c.fill("#0c0e14")
        c.line(0, floor + 1, c.width - 1, floor + 1, "#5a5048")
        looks = [("#4ab0c8", "#1e4a58"), ("#c870c0", "#4a2048")]
        for f, (edge, body) in zip(self.fight.fighters, looks):
            if f.state == "down":                            # lying down: no hurt boxes at all
                ax, ay = px(f.x - 22, 7)
                bx, by = px(f.x + 22, 0)
                c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), body, fill=True)
            for (x0, y0, x1, y1) in f.hurtboxes():
                ax, ay = px(x0, y1)
                bx, by = px(x1, y0)
                c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), body, fill=True)
                if self.boxes:
                    c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), edge)
            if self.boxes:
                x0, y0, x1, y1 = f.pushbox()
                ax, ay = px(x0, y1)
                bx, by = px(x1, y0)
                c.line(ax, by, bx, by, "#5ad06a")
        for i, f in enumerate(self.fight.fighters):
            live = f.phase == "active"
            for (x0, y0, x1, y1), left, hit in self.glow[i]:   # out now: bright; just gone: fading
                ax, ay = px(x0, y1)
                bx, by = px(x1, y0)
                colour = ("#ffd040" if hit else "#ff4a3a") if live else ("#8a6a20" if hit else "#7a2a24")
                c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), colour, fill=True)
            hx, hy = px(f.x, 0)                              # which way they face
            c.set(hx + 3 * f.facing, hy - int(46 * k / c.aspect), "#ffffff")

    def draw_strips(self, s: Surface, x: int, y: int, width: int) -> None:
        for i, (name, strip) in enumerate((("you", self.strips[0]), ("dummy", self.strips[1]))):
            s.text(x + 1, y + i, f"{name:<6}", "#c8c0b0")
            room = width - 9
            for j, code in enumerate(strip[-room:]):
                s.text(x + 8 + j, y + i, LETTERS.get(code, " "), f"#0c0e14 on {COLOURS.get(code, '#2a2e38')}")
        key = "  ".join(f"{LETTERS[c]} {c}" for c in ("startup", "active", "recovery", "hitstun", "blockstun", "down"))
        s.text(x + 1, y + 2, key[: width - 2], "#7a7468")

    def draw_moves(self, s: Surface, x: int, y: int, width: int) -> None:
        s.text(x, y, "move        s  a  r  hit blk", "bold #e0d0b0")
        for i, name in enumerate(self.moves):
            m = self.character.moves[name]
            on = self.last_move is m
            line = f"{i + 1} {name:<9}{m.startup:>2} {m.active:>2} {m.recovery:>2} {m.on_hit():+4d}{m.on_block():+4d}"
            s.text(x, y + 1 + i, line[:width], "bold #ffd27a" if on else "#c8c0b0")
        guards = ", ".join(f"{n} {self.character.moves[n].guard}" for n in self.moves
                           if self.character.moves[n].guard != "mid")
        s.text(x, y + 2 + len(self.moves), f"not mid: {guards}"[:width], "#7a7468")


__all__ = ["FramesScene", "DUMMY"]
