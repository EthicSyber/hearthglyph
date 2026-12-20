"""The frame-data lab: two fighters as their boxes, a move at a time, with every frame shown.

You are on the left; the dummy on the right stands, crouches, or guards (and breaks throws, if
you ask). Attack with the buttons and motions, and the strips underneath show each fighter frame
by frame, the way training modes do: startup, active, recovery, hitstun, blockstun, down. Your
inputs are listed as you make them, combos are counted, and after each exchange it says who could
act first and by how many frames (the advantage), worked out by playing it, beside the move's own
numbers.

    hearthglyph frames

z x c buttons, v throw · ←→ walk, ↓ crouch, motions like ↓↘→ z · 1-9 a move by number ·
d the dummy's guard · t it breaks throws · space pause · . one frame (paused) · b boxes ·
r reset · q quits.
"""
from __future__ import annotations

from ..engine.fight import ARROWS, CHARGE, FPS, METER, TRAINEE, Character, Fight, Fighter, Intent
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode

DUMMY = ("stand", "crouch", "guard standing", "guard crouching", "guard everything")
STAGE = 180.0
VIEW = 120.0                        # how much of the stage shows, following the fighters
COLOURS = {"startup": "#3fae5a", "active": "#e0443a", "recovery": "#3a78d8", "hitstun": "#e8c040",
           "blockstun": "#a070e0", "down": "#8a5a3a", "idle": "#2a2e38", "walk": "#2a2e38", "crouch": "#343846",
           "freeze": "#f0f0f0", "air": "#e8a040", "grabbed": "#d05090"}
LETTERS = {"startup": "s", "active": "A", "recovery": "r", "hitstun": "h", "blockstun": "b", "down": "d",
           "air": "^", "grabbed": "g"}
BUTTONS = ("z", "x", "c", "v")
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
        self.tech = False
        self.paused = False
        self.boxes = True
        self.reset()

    def reset(self) -> None:
        """Both back to the middle, the strips cleared."""
        self.fight = Fight(Fighter(self.character, STAGE / 2 - 15), Fighter(self.character, STAGE / 2 + 15),
                           width=STAGE)
        self.strips: list[list[str]] = [[], []]
        self.queued: str | None = None
        self.pressed: list[str] = []
        self.clock = 0.0
        self.combo = ""
        self.result = ""
        self.last_move = None
        self._watch: dict | None = None
        self.glow: list[list] = [[], []]           # recent hit boxes, with frames left to show
        self._dealt = 0

    # -------------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= min(9, len(self.moves)):
            self.queued = self.moves[int(k) - 1]
            if self.paused:
                self.step()
        elif k in BUTTONS:
            self.pressed.append(k)
            if self.paused:
                self.step()
        elif k == "t":
            self.tech = not self.tech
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
            if len(self.app.stack) > 1:
                self.app.pop(self)                          # back to whoever opened the lab
            else:
                self.app.quit()
        elif k in ("left", "right", "down", "up"):
            pass                                                 # read as held keys
        else:
            return False
        return True

    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    def axis(self) -> int:
        """Left or right; with both counted as held (a key the terminal didn't say was let go),
        the one pressed last."""
        held = getattr(self.app, "held", None)
        return held.axis("left", "right") if held is not None else 0

    def dummy_intent(self) -> Intent:
        """What the dummy does this frame."""
        you, it = self.fight.fighters
        if it.state == "grabbed":
            return Intent(button=it.character.throw_button if self.tech and it.frame >= 3 else None)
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
        mine = Intent(dx=self.axis(), crouch=self.held("down"), attack=self.queued,
                      button=self.pressed.pop(0) if self.pressed else None)
        self.queued = None
        fight = self.fight
        fight.fighters[0].meter = METER                      # the lab never runs out of meter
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
            if kind == "hit" and rest[0].attacker == 0:            # count the combo and its damage
                c = rest[0]
                self._dealt = (self._dealt + c.damage) if c.combo > 1 else c.damage
                self.combo = f"{c.combo} hit{'s' * (c.combo > 1)} · {self._dealt} damage"
            elif kind in ("throw", "tech", "grab"):
                self.result = {"grab": "grabbed…", "tech": "throw broken: both pushed apart, even",
                               "throw": "thrown"}[kind]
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
        side = 34 if W >= 90 else 0
        s.text(0, 0, " " * W, "on #10141c")
        s.text(1, 0, f"Frame data · {self.character.name} · dummy: {DUMMY[self.dummy]}"
               + (" · breaks throws" if self.tech else "") + (" · paused" if self.paused else ""),
               "#e0d0b0 on #10141c")
        rows = max(4, H - 7)
        c = PixelCanvas.for_cells(W - side, rows, self.mode, fill="#0c0e14")
        self.draw_stage(c)
        c.draw(s, 0, 1)
        if self.combo:
            s.text(2, 2, self.combo, "bold #ffd27a on #0c0e14")
        held = self.charged()
        if held:                                                 # how far a charge move is charged
            filled = min(10, held * 10 // CHARGE)
            ready = held >= CHARGE
            s.text(2, 3, "charge " + "█" * filled + "░" * (10 - filled) + ("  ready: → and the button" if ready else ""),
                   ("bold #ffd27a" if ready else "#a8a090") + " on #0c0e14")
        self.draw_strips(s, 0, 1 + rows, W - side)
        if self.result:
            s.text(1, H - 2, self.result[: W - side - 2], "bold #f0e0c0")
        if side:
            self.draw_moves(s, W - side + 1, 1, side - 2)
            self.draw_inputs(s, W - side + 1, 3 + len(self.moves), side - 2, H - 5 - len(self.moves))
        key_hints(s, H - 1, [("z x c", "attack"), ("v", "throw"), ("↓↘→ z", "special"), ("d", "dummy"),
                             ("t", "breaks"), ("space", "pause"), (".", "frame"), ("r", "reset"), ("q", "quit")], 1)

    def charged(self) -> int:
        """Frames you've been holding back (or down-back) for, up to now."""
        n = 0
        for _, direction, _, _ in reversed(self.fight.fighters[0].inputs.frames):
            if direction not in (1, 4, 7):
                break
            n += 1
        return n

    def how(self, name: str) -> str:
        """The input for a move: a button, a crouching button, a motion and a button, a throw."""
        ch = self.character
        for c in ch.commands:
            if c.move == name:
                return c.label
        for button, move in ch.crouch_normals.items():
            if move == name:
                return f"↓ {button}"
        for button, move in ch.normals.items():
            if move == name:
                return button
        return ch.throw_button or "" if name == "throw" else ""

    def draw_inputs(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        """Your inputs, newest first: each direction and button, and the frames it was held."""
        if height < 2:
            return
        s.text(x, y, "your inputs", "bold #e0d0b0")
        runs: list[list] = []
        for _, direction, button, _ in self.fight.fighters[0].inputs.frames:
            if runs and runs[-1][0] == direction and not button and not runs[-1][1]:
                runs[-1][2] += 1
            else:
                runs.append([direction, button, 1])
        for i, (direction, button, frames) in enumerate(reversed(runs[-(height - 1):])):
            text = f"{frames:>3} {ARROWS[direction]} {button or ''}"
            s.text(x, y + 1 + i, text[:width], "bold #ffd27a" if button else "#a8a090")

    def draw_stage(self, c: PixelCanvas) -> None:
        view = min(STAGE, VIEW)
        k = c.width / view
        mid = sum(f.x for f in self.fight.fighters) / 2
        ox = min(max(mid - view / 2, 0.0), STAGE - view)
        floor = c.height - 3

        def px(x: float, y: float) -> tuple[int, int]:
            return int((x - ox) * k), int(floor - y * k / c.aspect)
        c.fill("#0c0e14")
        c.line(0, floor + 1, c.width - 1, floor + 1, "#5a5048")
        looks = [("#4ab0c8", "#1e4a58"), ("#c870c0", "#4a2048")]
        drawn = [self.draw_sprite(c, f, px, k, i) for i, f in enumerate(self.fight.fighters)]
        for f, (edge, body), art in zip(self.fight.fighters, looks, drawn):
            if art:                                          # a picture: the boxes are outlines over it
                if self.boxes:
                    for (x0, y0, x1, y1) in f.hurtboxes():
                        ax, ay = px(x0, y1)
                        bx, by = px(x1, y0)
                        c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), edge)
                continue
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
                over_art = self.fight.fighters[i].character.art is not None
                c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), colour, fill=not over_art)
                if over_art and bx - ax > 2 and by - ay > 2:         # a second line: easier to see
                    c.rect(ax + 1, ay + 1, bx - ax - 2, by - ay - 2, colour)
            if f.character.art is None:
                hx, hy = px(f.x, 0)                          # which way they face
                c.set(hx + 3 * f.facing, hy - int(46 * k / c.aspect), "#ffffff")

    def draw_sprite(self, c: PixelCanvas, f: Fighter, px, k: float, i: int) -> bool:
        """The fighter's picture, turned to face the way they face; the dummy a little tinted."""
        rows = f.sprite()
        if rows is None:
            return False
        if f.facing < 0:
            rows = self._mirrored(rows)
        palette = f.character.art.palette
        if i == 1:
            palette = self._tinted(palette)
        w, h = len(rows[0]), len(rows)
        left, top = px(f.x - w / 2, f.y + h)
        right, bottom = px(f.x + w / 2, f.y)
        c.blit_scaled(left, top + 1, rows, palette, right - left, bottom - top)
        return True

    _mirror_cache: dict = {}

    def _mirrored(self, rows: list[str]) -> list[str]:
        key = id(rows)
        hit = self._mirror_cache.get(key)
        if hit is None or hit[0] is not rows:
            hit = (rows, [r[::-1] for r in rows])
            self._mirror_cache[key] = hit
        return hit[1]

    @staticmethod
    def _tinted(palette: dict) -> dict:
        from ..term.chroma import mix
        return {k: mix(v, "#c870c0", 0.35) for k, v in palette.items()}

    def draw_strips(self, s: Surface, x: int, y: int, width: int) -> None:
        for i, (name, strip) in enumerate((("you", self.strips[0]), ("dummy", self.strips[1]))):
            s.text(x + 1, y + i, f"{name:<6}", "#c8c0b0")
            room = width - 9
            for j, code in enumerate(strip[-room:]):
                s.text(x + 8 + j, y + i, LETTERS.get(code, " "), f"#0c0e14 on {COLOURS.get(code, '#2a2e38')}")
        key = "  ".join(f"{LETTERS[c]} {c}" for c in ("startup", "active", "recovery", "hitstun", "blockstun", "down"))
        s.text(x + 1, y + 2, key[: width - 2], "#7a7468")

    def draw_moves(self, s: Surface, x: int, y: int, width: int) -> None:
        s.text(x, y, "move      input  s  a  r  hit blk", "bold #e0d0b0")
        for i, name in enumerate(self.moves):
            m = self.character.moves[name]
            you = self.fight.fighters[0]
            on = self.last_move is m or (you.state == "attack" and you.move is m)     # what you're doing now, too
            line = (f"{name:<9}{self.how(name):<6}{m.startup:>2} {m.active:>2} {m.recovery:>2}"
                    f"{m.on_hit():+5d}{m.on_block():+4d}" if m.hit else f"{name:<9}{self.how(name):<6} (moves)")
            s.text(x, y + 1 + i, line[:width], "bold #ffd27a" if on else "#c8c0b0")


__all__ = ["FramesScene", "DUMMY"]
