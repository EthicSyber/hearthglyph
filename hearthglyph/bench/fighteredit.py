"""The fighter editor: a fighter's body, colours and build, poses, buttons and costumes.

Where the move editor works on one move at a time, this works on the fighter as a whole:

- **Body**: name, health, walking speeds, how fast the standing pictures cycle;
- **Look**: the colours (←→ turn the hue, shift ←→ lighter or darker, enter types one) and,
  for pictures drawn from poses, the build (limb lengths), drawn again as you change it;
- **Poses**: each pose's joint angles (``[`` ``]`` choose the pose, ↑↓ the joint, ←→ turn it);
- **Buttons**: which move each button makes standing and crouching, the commands (motions
  such as 236 with a button) and the throw button;
- **Costumes**: other colours for the same pictures; the Look tab colours the one you wear.

    hearthglyph fighteredit [FIGHTER.json]      # the sample fighter, unless given

1-5 or tab change tabs · F5 tries the fighter in the frame lab · ctrl+s saves · ctrl+z undoes.
"""
from __future__ import annotations

from dataclasses import fields, replace
from pathlib import Path
from typing import Any, Callable

from ..engine.fight import TRAINEE, Character, Command
from ..engine.fightart import BUILD, HEIGHT, LETTERS, Art, Pose
from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Scene, Surface, alert, ask_text, key_hints, pick_file
from ..term.chroma import darken, lighten, rgb, rotate
from ..term.chrome import Chrome
from ..term.dialogs import Command as Cmd
from ..term.pixels import PixelCanvas, pixel_mode

TABS = ("body", "look", "poses", "buttons", "costumes")
#: The buttons a fighter can have moves on.
BUTTONS = ("z", "x", "c", "v")
#: Body numbers: (field, label, step, lowest).
BODY = (("hp", "health", 50, 50), ("walk", "walk", 0.1, 0.1), ("back", "walk back", 0.1, 0.1))
JOINTS = tuple(f.name for f in fields(Pose))
JOINT_LABELS = {"lean": "lean", "head": "head", "f_arm": "front arm", "f_fore": "front forearm",
                "b_arm": "back arm", "b_fore": "back forearm", "f_thigh": "front thigh", "f_shin": "front shin",
                "b_thigh": "back thigh", "b_shin": "back shin", "crouch": "crouch", "lift": "lift"}
#: New costumes' clothes and belts, in turn.
COSTUMES = (("#34508a", "#c8a040"), ("#2a2a32", "#c03a2a"), ("#8a2a2a", "#1a1a1a"), ("#d8c060", "#5a3a20"),
            ("#3a6a40", "#e8e0d0"), ("#6a4a8a", "#e0c050"))
HISTORY = 200


class FighterEditor(Scene):
    """Edit a fighter as a whole.

    :param character: the fighter (or a path to its file)
    :param path: where Save writes (the file it came from, unless given)
    """
    animated = True
    mouse_moves = True

    def __init__(self, character: "Character | str | Path | None" = None, path: "str | Path | None" = None,
                 mode: str | None = None):
        if isinstance(character, (str, Path)):
            path = path or character
            character = Character.load(character)
        character = character if character is not None else TRAINEE
        if character.art is not None:                     # our own copy: edits never reach the original
            character = replace(character, art=character.art.copy())
        self.character: Character = character
        self.saved = character
        self.path = Path(path) if path is not None else None
        self.mode = mode or pixel_mode()
        self.tab = 0
        self.row = 0
        self.pose_i = 0
        self.worn = "default"
        self.clock = 0.0
        self.undo_stack: list[tuple[Character, str]] = []
        self.chrome = Chrome(self.commands, order=["File", "Fighter", "Costumes"],
                             tools=[("Save", "↓"), ("Undo", "↶"), "|", ("Try it in the lab", "⚔")])

    # ---------------------------------------------------------------- state
    @property
    def art(self) -> Art | None:
        return self.character.art

    @property
    def dirty(self) -> bool:
        return self.character is not self.saved

    @property
    def pose_names(self) -> list[str]:
        return list(self.art.poses) if self.art is not None else []

    def edit(self, fn: Callable[[Character], Character]) -> bool:
        """Replace the fighter with ``fn(a copy of it)``; refusals are shown, not raised. Undoable."""
        old = self.character
        work = replace(old, art=old.art.copy()) if old.art is not None else old
        try:
            new = fn(work)
        except (HearthValueError, TypeError, ValueError) as e:
            self._say(e.describe() if isinstance(e, HearthglyphException) else str(e))
            return False
        if new is None or new.to_data() == old.to_data():
            return False
        self.undo_stack.append((old, self.worn))
        del self.undo_stack[:-HISTORY]
        self.character = new
        return True

    def undo(self) -> None:
        if self.undo_stack:
            self.character, self.worn = self.undo_stack.pop()

    def _say(self, text: str) -> None:
        if self.app is not None:
            self.app.toast(text, "warn", 2.5)

    # ------------------------------------------------------------- the rows
    def rows(self) -> list[tuple[str, str, Any]]:
        """The current tab's rows: (kind, label, key)."""
        tab = TABS[self.tab]
        ch, art = self.character, self.art
        if tab == "body":
            out = [("name", "name", None)] + [("body", label, f) for f, label, *_ in BODY]
            if art is not None:
                out.append(("fps", "pictures a second", None))
            return out
        if tab == "look":
            if art is None:
                return []
            out = [("colour", name.replace("_", " "), letter) for letter, name in LETTERS.items()
                   if letter in self.palette()]
            if art.posed:
                out += [("build", name.replace("_", " "), name) for name in BUILD]
            return out
        if tab == "poses":
            return [("joint", JOINT_LABELS[j], j) for j in JOINTS] if art is not None and art.posed else []
        if tab == "buttons":
            out = []
            for b in BUTTONS:
                out.append(("normal", f"{b} standing", b))
                out.append(("crouch", f"{b} crouching", b))
            out += [("command", c.label, i) for i, c in enumerate(ch.commands)]
            out.append(("throw", "throw button", None))
            return out
        return [("costume", name, name) for name in ["default", *(art.costumes if art else {})]]

    def value(self, row: tuple[str, str, Any]) -> str:
        kind, _, key = row
        ch, art = self.character, self.art
        if kind == "name":
            return ch.name
        if kind == "body":
            return f"{getattr(ch, key):g}"
        if kind == "fps":
            return f"{art.fps:g}"
        if kind == "colour":
            return self.palette()[key]
        if kind == "build":
            return f"{getattr(art.look, key):g}"
        if kind == "joint":
            return f"{getattr(self.pose, key):g}"
        if kind == "normal":
            return ch.normals.get(key, "—")
        if kind == "crouch":
            return ch.crouch_normals.get(key, "—")
        if kind == "command":
            return ch.commands[key].move
        if kind == "throw":
            return ch.throw_button or "—"
        return "wearing" if key == self.worn else ""

    @property
    def pose(self) -> Pose:
        names = self.pose_names
        return self.art.poses[names[min(self.pose_i, len(names) - 1)]]

    def palette(self) -> dict[str, str]:
        """The colours worn now."""
        if self.art is None:
            return {}
        if self.worn == "default":
            return dict(self.art.palette)
        return {**self.art.palette, **self.art.costumes.get(self.worn, {})}

    # ------------------------------------------------------------- changes
    def nudge(self, by: int, shift: bool = False) -> None:
        rows = self.rows()
        if not rows:
            return
        kind, label, key = rows[min(self.row, len(rows) - 1)]
        if kind == "body":
            _, _, step, low = next(b for b in BODY if b[0] == key)
            step *= 5 if shift else 1

            def body(ch: Character) -> Character:
                v = max(low, round(getattr(ch, key) + by * step, 2))
                return replace(ch, **{key: int(v) if key == "hp" else v})
            self.edit(body)
        elif kind == "fps":
            self.edit(lambda ch: _art(ch, lambda a: setattr(a, "fps", max(0.5, min(30.0, a.fps + by * 0.5)))))
        elif kind == "colour":
            now = self.palette()[key]
            new = (lighten(now, 0.06) if by > 0 else darken(now, 0.06)) if shift else rotate(now, 10 * by)
            self.set_colour(key, new)
        elif kind == "build":
            step = 0.5 * (5 if shift else 1)

            def build(a: Art) -> None:
                a.look = replace(a.look, **{key: max(1.0, min(30.0, getattr(a.look, key) + by * step))})
                a.redraw()
            self.edit(lambda ch: _art(ch, build))
        elif kind == "joint":
            step = 15 if shift else 5
            name = self.pose_names[self.pose_i]

            def turn(a: Art) -> None:
                p = a.poses[name]
                top = 40.0 if key in ("crouch", "lift") else 360.0
                low = 0.0 if key in ("crouch", "lift") else -360.0
                v = getattr(p, key) + by * (1 if key in ("crouch", "lift") else step)
                a.poses[name] = replace(p, **{key: max(low, min(top, v))})
                a.redraw([name])
            self.edit(lambda ch: _art(ch, turn))
        elif kind in ("normal", "crouch"):
            table = "normals" if kind == "normal" else "crouch_normals"
            names = ["—", *self.character.moves]
            now = getattr(self.character, table).get(key, "—")
            pick = names[(names.index(now) + by) % len(names)]

            def button(ch: Character) -> Character:
                d = dict(getattr(ch, table))
                if pick == "—":
                    d.pop(key, None)
                else:
                    d[key] = pick
                return replace(ch, **{table: d})
            self.edit(button)
        elif kind == "command":
            names = list(self.character.moves)
            cmd = self.character.commands[key]
            pick = names[(names.index(cmd.move) + by) % len(names)]
            self.edit(lambda ch: _command(ch, key, replace(cmd, move=pick)))
        elif kind == "throw":
            choices = [None, *BUTTONS]
            pick = choices[(choices.index(self.character.throw_button) + by) % len(choices)]
            self.edit(lambda ch: replace(ch, throw_button=pick))

    def set_colour(self, letter: str, colour: str) -> bool:
        """Colour ``letter`` in the costume worn (its own colours: also its look)."""
        try:
            rgb(colour)
        except (ValueError, TypeError, HearthglyphException):
            self._say(f"not a colour: {colour!r}")
            return False
        worn = self.worn

        def paint(a: Art) -> None:
            if worn == "default":
                a.palette[letter] = colour
                if a.look is not None and letter in LETTERS:
                    a.look = replace(a.look, **{LETTERS[letter]: colour})
            else:
                a.costumes[worn][letter] = colour
        return self.edit(lambda ch: _art(ch, paint))

    def enter(self) -> None:
        rows = self.rows()
        if not rows:
            return
        kind, label, key = rows[min(self.row, len(rows) - 1)]
        if kind == "name":
            ask_text(self.app, "Name", "The fighter's name",
                     lambda v: v.strip() and self.edit(lambda ch: replace(ch, name=v.strip())),
                     value=self.character.name)
        elif kind == "colour":
            ask_text(self.app, label.capitalize(), "A colour, like #c03a2a",
                     lambda v: self.set_colour(key, v.strip()), value=self.palette()[key])
        elif kind == "command":
            ask_text(self.app, "Command", "Motion and button, like 236 z or [4]6 c",
                     lambda v: self.set_command(key, v), value=f"{self.character.commands[key].motion} "
                     f"{self.character.commands[key].button}")
        elif kind == "costume":
            self.worn = key
        else:
            self.nudge(1)

    def set_command(self, i: int, text: str) -> bool:
        parts = text.split()
        if len(parts) != 2:
            self._say("a motion and a button, like 236 z")
            return False
        cmd = self.character.commands[i]
        return self.edit(lambda ch: _command(ch, i, Command(parts[0], parts[1], cmd.move)))

    def add_command(self) -> None:
        specials = [n for n in self.character.moves if n not in self.character.normals.values()]
        move = (specials or list(self.character.moves))[0]
        if self.edit(lambda ch: replace(ch, commands=(*ch.commands, Command("236", "z", move)))):
            self.tab = TABS.index("buttons")
            self.row = 2 * len(BUTTONS) + len(self.character.commands) - 1

    def remove_command(self) -> None:
        rows = self.rows()
        kind, _, key = rows[min(self.row, len(rows) - 1)] if rows else ("", "", None)
        if kind != "command":
            self._say("choose a command on the Buttons tab first")
            return
        self.edit(lambda ch: replace(ch, commands=tuple(c for j, c in enumerate(ch.commands) if j != key)))

    def new_costume(self) -> None:
        if self.art is None:
            self._say("this fighter has no pictures")
            return
        n = len(self.art.costumes) + 1
        while f"costume {n}" in self.art.costumes:
            n += 1
        name = f"costume {n}"
        gi, belt = COSTUMES[(n - 1) % len(COSTUMES)]
        colours = {**self.palette(), "b": gi, "c": darken(gi, 0.12), "d": belt}
        if self.edit(lambda ch: _art(ch, lambda a: a.costumes.__setitem__(name, colours))):
            self.worn = name
            self.tab, self.row = TABS.index("costumes"), len(self.art.costumes)

    def remove_costume(self) -> None:
        if self.worn == "default":
            self._say("wear the costume to remove first (its own colours stay)")
            return
        worn = self.worn
        if self.edit(lambda ch: _art(ch, lambda a: a.costumes.pop(worn))):
            self.worn = "default"

    def rename_costume(self) -> None:
        if self.worn == "default":
            self._say("its own colours are always called default")
            return
        old = self.worn

        def go(name: str) -> None:
            name = name.strip()
            if not name or name == "default" or name in self.art.costumes:
                self._say("that name is empty or taken")
                return

            def rename(a: Art) -> None:
                a.costumes = {(name if k == old else k): v for k, v in a.costumes.items()}
            if self.edit(lambda ch: _art(ch, rename)):
                self.worn = name
        ask_text(self.app, "Rename the costume", "Its new name", go, value=old)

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

    def wearing(self) -> Character:
        """The fighter in the costume worn now."""
        if self.art is None:
            return self.character
        return replace(self.character, art=self.art.costume(self.worn))

    def try_it(self) -> None:
        """Play the fighter, in the costume worn, in the frame lab (Esc comes back)."""
        from .frames_ui import FramesScene
        self.app.push(FramesScene(self.wearing(), mode=self.mode))

    def open_moves(self) -> None:
        """Edit its moves in the move editor; q or Esc there comes back here with the changes
        (one undo step)."""
        from .moveedit import MoveEditor

        def back(edited: Character) -> None:
            if edited is not self.character:
                self.undo_stack.append((self.character, self.worn))
                self.character = edited
            self.app.pop(editor)
        editor = MoveEditor(self.character, path=self.path, mode=self.mode, back=back)
        self.app.push(editor)

    # --------------------------------------------------------------- input
    def commands(self) -> list[Cmd]:
        return [
            Cmd("Save", self.save, key="ctrl+s", group="File"),
            Cmd("Undo", self.undo, key="ctrl+z", group="File", enabled=bool(self.undo_stack)),
            Cmd("Quit", lambda: self.app.quit(), key="q", group="File"),
            Cmd("Try it in the lab", self.try_it, key="f5", group="Fighter"),
            Cmd("Edit its moves", self.open_moves, key="m", group="Fighter"),
            Cmd("New command", self.add_command, key="n", group="Fighter"),
            Cmd("Remove the command", self.remove_command, key="x", group="Fighter"),
            Cmd("New costume", self.new_costume, key="ctrl+n", group="Costumes"),
            Cmd("Rename the costume…", self.rename_costume, group="Costumes"),
            Cmd("Remove the costume", self.remove_costume, group="Costumes"),
        ]

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        rows = self.rows()
        if k in ("tab", "shift+tab"):
            self.tab = (self.tab + (1 if k == "tab" else -1)) % len(TABS)
            self.row = 0
        elif k in ("1", "2", "3", "4", "5"):
            self.tab, self.row = int(k) - 1, 0
        elif k in ("up", "down") and rows:
            self.row = (min(self.row, len(rows) - 1) + (1 if k == "down" else -1)) % len(rows)
        elif k in ("left", "right", "shift+left", "shift+right"):
            self.nudge(1 if k.endswith("right") else -1, shift="shift" in k)
        elif k in ("[", "]") and self.pose_names:
            self.pose_i = (self.pose_i + (1 if k == "]" else -1)) % len(self.pose_names)
        elif k == "enter":
            self.enter()
        elif k == "ctrl+p":
            from ..term import open_palette
            open_palette(self.app, self.commands)
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            for c in self.commands():
                if c.key == k and c.enabled:
                    c.action()
                    return True
            return False
        return True

    def update(self, dt: float) -> None:
        self.clock += min(dt, 0.1)
        if self.chrome.update(dt) and self.app is not None:
            self.app.dirty = True

    # ---------------------------------------------------------------- draw
    def picture(self) -> list[str] | None:
        """The rows shown: the chosen pose on the Poses tab, the move a button makes on the
        Buttons tab, else standing (cycling)."""
        art = self.art
        if art is None:
            return None
        tab = TABS[self.tab]
        if tab == "poses" and self.pose_names:
            return art.frames.get(self.pose_names[self.pose_i])
        if tab == "buttons":
            rows = self.rows()
            kind, _, key = rows[min(self.row, len(rows) - 1)]
            move = None
            if kind == "normal":
                move = self.character.normals.get(key)
            elif kind == "crouch":
                move = self.character.crouch_normals.get(key)
            elif kind == "command":
                move = self.character.commands[key].move
            if move is not None:
                return art.pose_for("attack", 0, move, "active")
        return art.pose_for("idle", int(self.clock * 60))

    def draw(self, s: Surface) -> None:
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = 38 if W >= 80 else 0
        s.text(0, 0, " " * W, "on #10141c")
        name = (self.path.name if self.path else self.character.name) + (" *" if self.dirty else "")
        x = 1
        for i, t in enumerate(TABS):
            label = f" {i + 1} {t} "
            s.text(x, 0, label, "bold #10141c on #ffd27a" if i == self.tab else "#c8c0b0 on #10141c")
            x += len(label) + 1
        s.text(x + 1, 0, f"· {name}"[: max(0, W - x - 2)], "#a8a090 on #10141c")
        rows = max(4, H - 3)
        c = PixelCanvas.for_cells(W - side, rows, self.mode, fill="#0c0e14")
        self.draw_preview(c)
        c.draw(s, 0, 1)
        if side:
            self.draw_side(s, W - side + 1, 1, side - 2, H - 3)
        hints = [("tab", "tabs"), ("↑↓", "choose"), ("←→", "change"), ("enter", "type")]
        if TABS[self.tab] == "poses":
            hints.append(("[ ]", "pose"))
        hints += [("f5", "try"), ("m", "moves"), ("ctrl+s", "save"), ("q", "quit")]
        key_hints(s, H - 1, hints, 1)
        self.chrome.draw_tips(full)

    def draw_preview(self, c: PixelCanvas) -> None:
        floor = c.height - 3
        c.line(0, floor + 1, c.width - 1, floor + 1, "#5a5048")
        rows = self.picture()
        k = max(1.0, (floor - 2) / HEIGHT)                     # canvas pixels a fighter pixel, down
        kx = k * c.aspect
        mid = c.width // 2
        if rows is not None:
            w, h = len(rows[0]), len(rows)
            c.blit_scaled(int(mid - w * kx / 2), int(floor - h * k) + 1, rows, self.palette(),
                          int(w * kx), int(h * k))
        if TABS[self.tab] == "body":                         # its hurt and push boxes
            boxes = [(b, "#4ab0c8") for b in self.character.stand_hurt] + [(self.character.push, "#8a8a9a")]
            for b, colour in boxes:
                ax, ay = int(mid + b.x * kx), int(floor - (b.y + b.h) * k)
                c.rect(ax, ay, max(1, int(b.w * kx)), max(1, int(b.h * k)), colour)

    def draw_side(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        tab = TABS[self.tab]
        rows = self.rows()
        title = {"body": "the fighter", "look": "colours and build", "poses": "pose",
                 "buttons": "buttons and commands", "costumes": "costumes"}[tab]
        if tab == "poses" and self.pose_names:
            title = f"pose {self.pose_i + 1}/{len(self.pose_names)}: {self.pose_names[self.pose_i]}"
        s.text(x, y, title[:width], "bold #ffd27a")
        if not rows:
            note = ("no pictures" if self.art is None else
                    "these pictures were drawn by hand: colours only")
            s.text(x, y + 2, note[:width], "#a8a090")
            return
        sel = min(self.row, len(rows) - 1)
        top = max(0, min(sel - (height - 4) // 2, len(rows) - (height - 3)))
        for i, row in enumerate(rows[top:top + height - 3]):
            j = top + i
            on = j == sel
            kind, label, key = row
            v = self.value(row)
            r = y + 2 + i
            s.text(x, r, (("› " if on else "  ") + f"{label:<15}")[:width], "bold #f0e0c0" if on else "#c8c0b0")
            if kind == "colour":
                s.text(x + 17, r, "  ", f"on {v}")
                s.text(x + 20, r, v[: max(0, width - 20)], "#c8c0b0")
            else:
                s.text(x + 17, r, v[: max(0, width - 17)], "bold #ffd27a" if on else "#e0d0b0")


def _art(ch: Character, fn: Callable[[Art], Any]) -> Character:
    """``ch`` (already a working copy) with ``fn`` done to its pictures."""
    if ch.art is None:
        raise HearthValueError("this fighter has no pictures")
    fn(ch.art)
    return ch


def _command(ch: Character, i: int, cmd: Command) -> Character:
    return replace(ch, commands=tuple(cmd if j == i else c for j, c in enumerate(ch.commands)))


__all__ = ["BUTTONS", "FighterEditor", "TABS"]
