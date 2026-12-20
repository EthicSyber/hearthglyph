"""The move editor: a fighter's moves, frame by frame, with their pictures and boxes.

Pick a move and step through it: the picture for each frame, its hit boxes on the active frames
(and whether they reach a dummy standing in front), its hurt boxes, and a strip of every frame.
Change its numbers (startup, active, recovery, damage, stun, pushback...) with ← →, move and
resize its hit boxes, choose the pictures for each phase, play it against the dummy in the frame
lab, and save the whole fighter.

    hearthglyph moveedit [FIGHTER.json]      # the sample fighter, unless given

↑↓ choose a number, ←→ change it (shift: by 5) · tab the moves / numbers / boxes · , . a frame
· space play · in boxes: arrows move, [ ] width, - = height, n new, x remove · p the picture ·
f5 try it on the dummy · ctrl+s save · ctrl+z undo · q quits.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from ..engine.fight import FPS, GUARDS, TRAINEE, Box, Character, Fighter, Move, overlap
from ..errors import HearthglyphException, HearthValueError
from ..term import Command, Key, Scene, Surface, alert, ask_text, key_hints, pick_file
from ..term.chrome import Chrome
from ..term.pixels import PixelCanvas, pixel_mode

#: The numbers the editor offers, in order: (field, label, kind, step).
FIELDS = (("startup", "startup", "int", 1), ("active", "active", "int", 1), ("recovery", "recovery", "int", 1),
          ("damage", "damage", "int", 5), ("chip", "chip", "int", 1), ("hitstun", "hitstun", "int", 1),
          ("blockstun", "blockstun", "int", 1), ("hitstop", "hit-stop", "int", 1),
          ("pushback", "pushback", "float", 1.0), ("block_push", "block push", "float", 1.0),
          ("advance", "advance", "float", 0.2), ("launch", "launch", "float", 0.5),
          ("invuln", "untouchable", "int", 1), ("guard", "guard", "choice", 0),
          ("knockdown", "knockdown", "bool", 0), ("crouching", "crouching", "bool", 0),
          ("throw", "throw", "bool", 0), ("tracks", "tracks", "bool", 0), ("cancels", "cancels into", "text", 0))
PANES = ("moves", "numbers", "boxes")
HISTORY = 200


class MoveEditor(Scene):
    """Edit one fighter's moves.

    :param character: the fighter (or a path to its file)
    :param path: where Save writes (the file it came from, unless given)
    :param back: called with the fighter (as edited) on q or Esc, instead of quitting (for
        editors that open this one)
    """
    animated = True
    mouse_moves = True

    def __init__(self, character: "Character | str | Path | None" = None, path: "str | Path | None" = None,
                 mode: str | None = None, back: Callable[[Character], Any] | None = None):
        if isinstance(character, (str, Path)):
            path = path or character
            character = Character.load(character)
        self.back = back
        self.character: Character = character if character is not None else TRAINEE
        self.path = Path(path) if path is not None else None
        self.mode = mode or pixel_mode()
        self.names = list(self.character.moves)
        self.move_i = 0
        self.field_i = 0
        self.box_i = 0
        self.pane = 0
        self.frame = 1
        self.playing = False
        self.clock = 0.0
        self.undo_stack: list[Character] = []
        self.saved = self.character
        self.chrome = Chrome(self.commands, order=["File", "Move", "Boxes", "Frames"],
                             tools=[("Save", "↓"), ("Undo", "↶"), "|", ("Play", "▶"), ("Try it on the dummy", "⚔"),
                                    "|", ("New hit box", "⊞"), ("Remove the hit box", "✕")])

    # ---------------------------------------------------------------- state
    @property
    def move(self) -> Move:
        return self.character.moves[self.names[self.move_i]]

    @property
    def dirty(self) -> bool:
        return self.character is not self.saved

    def change(self, fn: Callable[[Move], Move], why: str = "") -> bool:
        """Replace the chosen move with ``fn(move)``; refused (and said why) if the move isn't
        valid. Undoable."""
        try:
            new = fn(self.move)
        except (HearthValueError, TypeError, ValueError) as e:
            self._say(str(e) if not isinstance(e, HearthglyphException) else e.describe())
            return False
        if new == self.move:
            return False
        old = self.character
        moves = dict(old.moves)
        moves[new.name] = new
        if new.name != self.move.name:
            del moves[self.move.name]
        try:
            self.character = replace(old, moves=moves)
        except HearthValueError as e:
            self._say(e.describe())
            return False
        self.undo_stack.append(old)
        del self.undo_stack[:-HISTORY]
        self.names = list(self.character.moves)
        self.move_i = self.names.index(new.name)
        self.frame = min(self.frame, self.move.total)
        return True

    def undo(self) -> None:
        if self.undo_stack:
            self.character = self.undo_stack.pop()
            self.names = list(self.character.moves)
            self.move_i = min(self.move_i, len(self.names) - 1)
            self.frame = max(1, min(self.frame, self.move.total))

    def _say(self, text: str) -> None:
        if self.app is not None:
            self.app.toast(text, "warn", 2.5)

    # -------------------------------------------------------------- numbers
    def value(self, field: str) -> Any:
        v = getattr(self.move, field)
        return ", ".join(v) if field == "cancels" else v

    def nudge(self, by: int) -> None:
        """Change the chosen number (or choice, or yes/no) by ``by`` steps."""
        field, _, kind, step = FIELDS[self.field_i]
        if kind == "int":
            self.change(lambda m: replace(m, **{field: max(0, getattr(m, field) + by * step)}))
        elif kind == "float":
            self.change(lambda m: replace(m, **{field: round(getattr(m, field) + by * step, 2)}))
        elif kind == "choice":
            i = (GUARDS.index(self.move.guard) + by) % len(GUARDS)
            self.change(lambda m: replace(m, guard=GUARDS[i]))
        elif kind == "bool":
            self.change(lambda m: replace(m, **{field: not getattr(m, field)}))
        elif kind == "text":
            self.ask_cancels()

    def ask_cancels(self) -> None:
        def take(text: str) -> None:
            names = tuple(n.strip() for n in text.replace(";", ",").split(",") if n.strip())
            unknown = [n for n in names if n != "specials" and n not in self.character.moves]
            if unknown:
                self._say(f"no move called {unknown[0]!r}")
                return
            self.change(lambda m: replace(m, cancels=names))
        ask_text(self.app, "Cancels into", "Moves, by name, with commas (\"specials\" for every special)", take,
                 value=", ".join(self.move.cancels))

    # ---------------------------------------------------------------- boxes
    def box_change(self, dx: float = 0, dy: float = 0, dw: float = 0, dh: float = 0) -> None:
        """Move or resize the chosen hit box."""
        if not self.move.hit:
            return
        i = min(self.box_i, len(self.move.hit) - 1)

        def edit(m: Move) -> Move:
            b = m.hit[i]
            boxes = list(m.hit)
            boxes[i] = Box(b.x + dx, b.y + dy, max(1.0, b.w + dw), max(1.0, b.h + dh))
            return replace(m, hit=tuple(boxes))
        self.change(edit)

    def add_box(self) -> None:
        last = self.move.hit[-1] if self.move.hit else Box(4, 20, 16, 10)
        if self.change(lambda m: replace(m, hit=m.hit + (Box(last.x + 4, last.y, last.w, last.h),))):
            self.box_i = len(self.move.hit) - 1

    def remove_box(self) -> None:
        if not self.move.hit:
            return
        i = min(self.box_i, len(self.move.hit) - 1)
        if self.change(lambda m: replace(m, hit=m.hit[:i] + m.hit[i + 1:])):
            self.box_i = max(0, i - 1)

    # -------------------------------------------------------------- pictures
    def phase_now(self) -> tuple[str, int, int]:
        """The phase of the frame shown, how long the phase is, and where in it the frame is."""
        m, f = self.move, self.frame
        phase = m.phase(f)
        start, length = {"startup": (1, m.startup), "active": (m.startup + 1, m.active),
                         "recovery": (m.startup + m.active + 1, m.recovery)}[phase]
        return phase, max(1, length), f - start + 1

    def cycle_picture(self, by: int = 1) -> None:
        """Change the picture shown for this frame's part of the phase to the next one the
        fighter has."""
        art = self.character.art
        if art is None:
            self._say("this fighter has no pictures")
            return
        phase, length, at = self.phase_now()
        names = list(art.moves.get(self.move.name, {}).get(phase, [])) or ["idle"]
        slot = min(len(names) - 1, (at - 1) * len(names) // length)
        frames = sorted(art.frames)
        now = names[slot] if names[slot] in frames else frames[0]
        names[slot] = frames[(frames.index(now) + by) % len(frames)]
        old = self.character
        moves = {k: dict(v) for k, v in art.moves.items()}
        moves.setdefault(self.move.name, {})[phase] = names
        new_art = replace(art, moves=moves)
        self.character = replace(old, art=new_art)
        self.undo_stack.append(old)

    # --------------------------------------------------------------- files
    def save(self) -> None:
        if self.path is None:
            name = self.character.name.lower().replace(" ", "-") + ".json"
            pick_file(self.app, Path.cwd(), mode="save", name=name,
                      on_pick=lambda p: (setattr(self, "path", Path(p)), self.save()))
            return
        try:
            self.character.save(self.path)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.saved = self.character
        self.app.toast(f"Saved {self.path.name}", "good", 2)

    def try_it(self) -> None:
        """Play the fighter in the frame lab (Esc comes back)."""
        from .frames_ui import FramesScene
        lab = FramesScene(self.character, mode=self.mode)
        lab.queued = self.move.name
        self.app.push(lab)

    # --------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        return [
            Command("Save", self.save, key="ctrl+s", group="File"),
            Command("Undo", self.undo, key="ctrl+z", group="File", enabled=bool(self.undo_stack)),
            Command("Back" if self.back else "Quit", self.leave, key="q", group="File"),
            Command("Rename the move…", self.rename, group="Move"),
            Command("Copy the move…", self.copy, group="Move"),
            Command("Cancels into…", self.ask_cancels, group="Move"),
            Command("Try it on the dummy", self.try_it, key="f5", group="Move"),
            Command("New hit box", self.add_box, key="n", group="Boxes"),
            Command("Remove the hit box", self.remove_box, key="x", group="Boxes"),
            Command("Play", lambda: setattr(self, "playing", not self.playing), key="space", group="Frames"),
            Command("Next frame", lambda: self.step(1), key=".", group="Frames"),
            Command("Previous frame", lambda: self.step(-1), key=",", group="Frames"),
            Command("Next picture", self.cycle_picture, key="p", group="Frames"),
        ]

    def rename(self) -> None:
        def go(name: str) -> None:
            name = name.strip()
            if not name or name in self.character.moves:
                self._say("that name is empty or taken")
                return
            self.rename_to(name)
        ask_text(self.app, "Rename", "The move's new name", go, value=self.move.name)

    def rename_to(self, new: str) -> None:
        """Rename the chosen move, and point its buttons, commands, cancels and pictures at it."""
        ch, old = self.character, self.move.name
        moves = {(new if n == old else n): replace(m, name=new if n == old else n,
                                                    cancels=tuple(new if c == old else c for c in m.cancels))
                 for n, m in ch.moves.items()}
        art = ch.art
        if art is not None and old in art.moves:
            art = replace(art, moves={(new if k == old else k): v for k, v in art.moves.items()})
        self.character = replace(
            ch, moves=moves, art=art,
            normals={b: (new if n == old else n) for b, n in ch.normals.items()},
            crouch_normals={b: (new if n == old else n) for b, n in ch.crouch_normals.items()},
            commands=tuple(replace(c, move=new) if c.move == old else c for c in ch.commands))
        self.undo_stack.append(ch)
        self.names = list(self.character.moves)
        self.move_i = self.names.index(new)

    def copy(self) -> None:
        def go(name: str) -> None:
            name = name.strip()
            if not name or name in self.character.moves:
                self._say("that name is empty or taken")
                return
            old = self.character
            new = replace(self.move, name=name)
            art = old.art
            if art is not None and self.move.name in art.moves:
                art = replace(art, moves={**art.moves, name: dict(art.moves[self.move.name])})
            self.character = replace(old, moves={**old.moves, name: new}, art=art)
            self.undo_stack.append(old)
            self.names = list(self.character.moves)
            self.move_i = self.names.index(name)
        ask_text(self.app, "Copy the move", "The copy's name", go, value=self.move.name + "2")

    def leave(self) -> None:
        """Back to whoever opened the editor, or quit."""
        if self.back is not None:
            self.back(self.character)
        else:
            self.app.quit()

    def step(self, by: int) -> None:
        self.playing = False
        self.frame = (self.frame - 1 + by) % self.move.total + 1

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        pane = PANES[self.pane]
        if k in ("tab", "shift+tab"):
            self.pane = (self.pane + (1 if k == "tab" else -1)) % len(PANES)
        elif k == "ctrl+p":
            from ..term import open_palette
            open_palette(self.app, self.commands)
        elif pane == "moves" and k in ("up", "down"):
            self.move_i = (self.move_i + (1 if k == "down" else -1)) % len(self.names)
            self.frame, self.box_i = 1, 0
        elif pane == "numbers" and k in ("up", "down"):
            self.field_i = (self.field_i + (1 if k == "down" else -1)) % len(FIELDS)
        elif pane == "numbers" and k in ("left", "right", "shift+left", "shift+right"):
            self.nudge((5 if "shift" in k else 1) * (1 if k.endswith("right") else -1))
        elif pane == "numbers" and k == "enter":
            self.nudge(1)
        elif pane == "boxes" and k in ("left", "right", "up", "down"):
            self.box_change(dx={"left": -1, "right": 1}.get(k, 0), dy={"up": 1, "down": -1}.get(k, 0))
        elif pane == "boxes" and k in ("[", "]", "-", "="):
            self.box_change(dw={"[": -1, "]": 1}.get(k, 0), dh={"-": -1, "=": 1}.get(k, 0))
        elif pane == "boxes" and k in ("shift+tab",):
            pass
        elif pane == "boxes" and k == "b":
            if self.move.hit:
                self.box_i = (self.box_i + 1) % len(self.move.hit)
        elif k in ("q", "escape"):
            self.leave()
        else:
            for c in self.commands():
                if c.key == k and c.enabled:
                    c.action()
                    return True
            return False
        return True

    def update(self, dt: float) -> None:
        if self.chrome.update(dt) and self.app is not None:
            self.app.dirty = True
        if self.playing:
            self.clock += min(dt, 0.1)
            while self.clock >= 1 / FPS * 2:                    # at half speed, to be seen
                self.clock -= 1 / FPS * 2
                self.frame = self.frame % self.move.total + 1

    # ---------------------------------------------------------------- draw
    def posed(self) -> tuple[Fighter, Fighter]:
        """The fighter at the frame shown, and the dummy in front of them."""
        me = Fighter(self.character, 60.0, 1)
        me.state, me.move, me.frame = "attack", self.move, self.frame
        them = Fighter(self.character, 90.0, -1)
        return me, them

    def reaches(self) -> bool:
        """Do the hit boxes on this frame touch the dummy?"""
        me, them = self.posed()
        return any(overlap(h, u) for h in me.hitboxes() for u in them.hurtboxes())

    def draw(self, s: Surface) -> None:
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = 36 if W >= 90 else 0
        name = (self.path.name if self.path else self.character.name) + (" *" if self.dirty else "")
        s.text(0, 0, " " * W, "on #10141c")
        m = self.move
        s.text(1, 0, f"Moves · {name} · {m.name} · frame {self.frame} of {m.total} ({m.phase(self.frame)})",
               "#e0d0b0 on #10141c")
        rows = max(4, H - 6)
        c = PixelCanvas.for_cells(W - side, rows, self.mode, fill="#0c0e14")
        self.draw_stage(c)
        c.draw(s, 0, 1)
        self.draw_strip(s, 1, 1 + rows, W - side - 2)
        reach = self.reaches()
        s.text(1, 2 + rows, (f"on hit {m.on_hit():+d} · on block {m.on_block():+d} · "
                             + ("reaches the dummy" if reach else "out of reach" if m.phase(self.frame) == "active"
                                else ""))[: W - side - 2], "#ffd27a" if reach else "#a8a090")
        if side:
            self.draw_side(s, W - side + 1, 1, side - 2, H - 3)
        key_hints(s, H - 1, [("tab", PANES[(self.pane + 1) % 3]), ("↑↓ ←→", "change"), (", .", "frame"),
                             ("space", "play"), ("p", "picture"), ("f5", "try"), ("ctrl+s", "save"),
                             ("ctrl+z", "undo"), ("q", "quit")], 1)
        self.chrome.draw_tips(full)

    def draw_stage(self, c: PixelCanvas) -> None:
        view = 100.0
        k = c.width / view
        floor = c.height - 3

        def px(x: float, y: float) -> tuple[int, int]:
            return int((x - 25) * k), int(floor - y * k / c.aspect)
        c.line(0, floor + 1, c.width - 1, floor + 1, "#5a5048")
        me, them = self.posed()
        for f, tint in ((them, True), (me, False)):
            rows = f.sprite()
            if rows is not None:
                if f.facing < 0:
                    rows = [r[::-1] for r in rows]
                pal = f.character.art.palette
                if tint:
                    from ..term.chroma import mix
                    pal = {a: mix(v, "#5a5a70", 0.6) for a, v in pal.items()}
                w, h = len(rows[0]), len(rows)
                left, top = px(f.x - w / 2, f.y + h)
                right, bottom = px(f.x + w / 2, f.y)
                c.blit_scaled(left, top + 1, rows, pal, right - left, bottom - top)
            for (x0, y0, x1, y1) in f.hurtboxes():
                ax, ay = px(x0, y1)
                bx, by = px(x1, y0)
                c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), "#4ab0c8" if f is me else "#6a6a80")
        active = me.phase == "active"
        for i, b in enumerate(self.move.hit):
            x0, y0, x1, y1 = b.at(me.x, me.y, me.facing)
            ax, ay = px(x0, y1)
            bx, by = px(x1, y0)
            chosen = PANES[self.pane] == "boxes" and i == min(self.box_i, len(self.move.hit) - 1)
            colour = ("#ffd040" if chosen else "#ff4a3a") if active else ("#8a6a20" if chosen else "#5a2a24")
            c.rect(ax, ay, max(1, bx - ax), max(1, by - ay), colour)
            if bx - ax > 2 and by - ay > 2:
                c.rect(ax + 1, ay + 1, bx - ax - 2, by - ay - 2, colour)

    def draw_strip(self, s: Surface, x: int, y: int, width: int) -> None:
        m = self.move
        colours = {"startup": "#3fae5a", "active": "#e0443a", "recovery": "#3a78d8"}
        letters = {"startup": "s", "active": "A", "recovery": "r"}
        start = max(0, min(self.frame - width // 2, m.total - width))
        for i in range(start, min(m.total, start + width)):
            f = i + 1
            ph = m.phase(f)
            here = f == self.frame
            s.text(x + i - start, y, "▼" if here else letters[ph],
                   f"bold #ffffff on {colours[ph]}" if here else f"#0c0e14 on {colours[ph]}")

    def draw_side(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        pane = PANES[self.pane]

        def title(row: int, text: str, on: bool) -> None:
            s.text(x, row, text, "bold #ffd27a" if on else "bold #a8a090")
        title(y, "moves", pane == "moves")
        top = max(0, self.move_i - 4)
        shown = self.names[top:top + 5]
        for i, n in enumerate(shown):
            on = top + i == self.move_i
            s.text(x, y + 1 + i, (("› " if on else "  ") + n)[:width], "bold #f0e0c0" if on else "#c8c0b0")
        row = y + 7
        title(row, "numbers", pane == "numbers")
        first = max(0, min(self.field_i - (height - 18) // 2, len(FIELDS) - max(1, height - 16)))
        for j, (field, label, kind, _) in enumerate(FIELDS[first:]):
            r = row + 1 + j
            if r >= y + height - 7:
                break
            i = first + j
            v = self.value(field)
            shown = ("yes" if v else "no") if kind == "bool" else f"{v:g}" if kind == "float" else (v or "—")
            text = f"{label:<13}{shown}"
            on = pane == "numbers" and i == self.field_i
            s.text(x, r, (("› " if on else "  ") + text)[:width], "bold #f0e0c0" if on else "#c8c0b0")
        row = y + height - 6
        title(row, "hit boxes", pane == "boxes")
        for i, b in enumerate(self.move.hit[:4]):
            on = pane == "boxes" and i == min(self.box_i, len(self.move.hit) - 1)
            text = f"{i + 1} x {b.x:g} y {b.y:g} w {b.w:g} h {b.h:g}"
            s.text(x, row + 1 + i, (("› " if on else "  ") + text)[:width], "bold #ffd040" if on else "#c8c0b0")
        if not self.move.hit:
            s.text(x, row + 1, "  none (n adds one)", "#7a7468")


__all__ = ["FIELDS", "MoveEditor"]
