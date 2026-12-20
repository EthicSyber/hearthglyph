"""The stage editor: a fighting stage's sky, floor and layers, with the view scrolling across it.

The list on the right holds the stage itself (its name, width, sky and floor) and then its
layers, back to front; tab moves between the list and the chosen one's settings. ←→ change a
setting (shift: five times as much); a colour turns its hue, shift makes it lighter or darker,
and enter types one. `,` and `.` scroll the view across the stage (watch the parallax).

    hearthglyph stageedit [STAGE.json | NAME]      # a built-in stage by name, or a file

n adds a layer (a sun, stars, hills, a band or a prop) · x removes it · [ ] move it back or
forward · F5 fights on the stage · ctrl+s saves · ctrl+z undoes · q quits.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from ..engine.stage import BAND_STYLES, FLOORS, KINDS, PROPS, STAGES, USES, Layer, Stage, stage as load_stage
from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Scene, Surface, alert, ask_text, key_hints, pick_file
from ..term.chroma import darken, lighten, rgb, rotate
from ..term.chrome import Chrome
from ..term.dialogs import Command
from ..term.pixels import PixelCanvas, pixel_mode

#: Each setting: (label, kind, step) — kind number, colour, choice, text.
SETTINGS = {"name": ("name", "text", 0), "width": ("width", "number", 20), "floor": ("floor", "colour", 0),
            "edge": ("floor's edge", "colour", 0), "lines": ("floor's lines", "colour", 0),
            "pattern": ("floor pattern", "choice", 0),
            "depth": ("depth", "number", 0.05), "color": ("colour", "colour", 0), "x": ("across", "number", 5),
            "y": ("up", "number", 2), "size": ("size", "number", 1), "seed": ("shape", "number", 1),
            "count": ("how many", "number", 5), "prop": ("picture", "choice", 0), "gap": ("again every", "number", 10),
            "style": ("style", "choice", 0)}
CHOICES = {"pattern": FLOORS, "prop": tuple(PROPS), "style": BAND_STYLES}
NEW = {"sun": Layer("sun", 0.1, "#f0c070", x=200, y=60, size=9),
       "stars": Layer("stars", 0.05, "#f0f0e0", count=60, seed=1),
       "hills": Layer("hills", 0.3, "#3a3050", size=30, seed=1),
       "band": Layer("band", 0.8, "#4a3a30", y=0, size=10, style="planks"),
       "prop": Layer("prop", 0.7, prop="lantern", x=160, y=40, size=24, gap=80)}
HISTORY = 200


class StageEditor(Scene):
    """Edit a stage.

    :param stage: a :class:`Stage`, a built-in stage's key or a stage file
    :param path: where Save writes (the file it came from, unless given)
    """
    animated = True
    mouse_moves = True

    def __init__(self, stage: "Stage | str | Path | None" = None, path: "str | Path | None" = None,
                 mode: str | None = None):
        if path is None and stage is not None and not isinstance(stage, Stage) and str(stage) not in STAGES:
            path = stage
        self.stage: Stage = load_stage(stage)
        self.saved = self.stage.to_data()
        self.path = Path(path) if path is not None else None
        self.mode = mode or pixel_mode()
        self.item = 0                     # 0: the stage itself; then the layers
        self.row = 0
        self.pane = 0                     # 0: the list, 1: the settings
        self.ox = 0.0
        self.time = 0.0
        self.undo_stack: list[Stage] = []
        self.chrome = Chrome(self.commands, order=["File", "Layer", "Add"],
                             tools=[("Save", "↓"), ("Undo", "↶"), "|", ("Fight here", "⚔")])

    # ---------------------------------------------------------------- state
    @property
    def dirty(self) -> bool:
        return self.stage.to_data() != self.saved

    @property
    def layer(self) -> Layer | None:
        return self.stage.layers[self.item - 1] if self.item > 0 else None

    def names(self) -> list[str]:
        """The stage's sky colours count as settings too: ``sky 1``…"""
        if self.layer is None:
            return ["name", "width", *(f"sky {i + 1}" for i in range(len(self.stage.sky))), "floor", "edge",
                    "lines", "pattern"]
        return list(USES[self.layer.kind])

    def edit(self, fn: Callable[[Stage], Any]) -> bool:
        """Change a copy of the stage with ``fn`` (refused and said why if it isn't valid). Undoable."""
        old = self.stage
        work = old.copy()
        try:
            fn(work)
            new = Stage.from_data(work.to_data())
        except (HearthValueError, TypeError, ValueError, HearthglyphException) as e:
            self._say(e.describe() if isinstance(e, HearthglyphException) else str(e))
            return False
        if new.to_data() == old.to_data():
            return False
        self.undo_stack.append(old)
        del self.undo_stack[:-HISTORY]
        self.stage = new
        return True

    def undo(self) -> None:
        if self.undo_stack:
            self.stage = self.undo_stack.pop()
            self.item = min(self.item, len(self.stage.layers))

    def _say(self, text: str) -> None:
        if self.app is not None:
            self.app.toast(text, "warn", 2.5)

    # ----------------------------------------------------------- settings
    def get(self, name: str) -> Any:
        if name.startswith("sky "):
            return self.stage.sky[int(name[4:]) - 1]
        return getattr(self.layer if self.layer is not None else self.stage, name)

    def put(self, name: str, value: Any) -> bool:
        i = self.item

        def change(st: Stage) -> None:
            if name.startswith("sky "):
                sky = list(st.sky)
                sky[int(name[4:]) - 1] = value
                st.sky = tuple(sky)
            elif i == 0:
                setattr(st, name, value)
            else:
                st.layers[i - 1] = replace(st.layers[i - 1], **{name: value})
        return self.edit(change)

    def kind(self, name: str) -> tuple[str, str, float]:
        return ("sky " + name[4:], "colour", 0) if name.startswith("sky ") else SETTINGS[name]

    def nudge(self, by: int, shift: bool = False) -> None:
        names = self.names()
        name = names[min(self.row, len(names) - 1)]
        label, kind, step = self.kind(name)
        now = self.get(name)
        if kind == "number":
            v = now + by * step * (5 if shift else 1)
            v = round(v, 2) if isinstance(step, float) else int(v)
            if name in ("seed", "count", "gap", "x", "y"):
                v = max(0, v) if name != "x" else v
            self.put(name, v)
        elif kind == "colour":
            self.put(name, (lighten(now, 0.06) if by > 0 else darken(now, 0.06)) if shift else rotate(now, 10 * by))
        elif kind == "choice":
            options = CHOICES[name]
            self.put(name, options[(options.index(now) + by) % len(options)])
        elif kind == "text":
            self.enter()

    def enter(self) -> None:
        names = self.names()
        name = names[min(self.row, len(names) - 1)]
        label, kind, _ = self.kind(name)
        if kind == "text":
            ask_text(self.app, "Name", "The stage's name", lambda v: v.strip() and self.put(name, v.strip()),
                     value=self.get(name))
        elif kind == "colour":
            def take(v: str) -> None:
                try:
                    rgb(v.strip())
                except (ValueError, TypeError, HearthglyphException):
                    self._say(f"not a colour: {v!r}")
                    return
                self.put(name, v.strip())
            ask_text(self.app, label.capitalize(), "A colour, like #c03a2a", take, value=self.get(name))
        else:
            self.nudge(1)

    # --------------------------------------------------------------- layers
    def add(self, kind: str) -> None:
        if kind not in KINDS:
            raise HearthValueError(f"a layer is one of {', '.join(KINDS)}", value=kind)
        at = self.item if self.item > 0 else len(self.stage.layers)
        new = replace(NEW[kind], x=self.ox + NEW[kind].x) if kind in ("sun", "prop") else NEW[kind]
        if self.edit(lambda st: st.layers.insert(at, replace(new))):
            self.item, self.pane, self.row = at + 1, 1, 0

    def remove(self) -> None:
        if self.layer is None:
            self._say("choose a layer first")
            return
        i = self.item - 1
        if self.edit(lambda st: st.layers.pop(i)):
            self.item = min(self.item, len(self.stage.layers))

    def move(self, by: int) -> None:
        """Move the chosen layer back (drawn sooner) or forward."""
        if self.layer is None:
            return
        i, j = self.item - 1, self.item - 1 + by
        if not 0 <= j < len(self.stage.layers):
            return

        def swap(st: Stage) -> None:
            st.layers[i], st.layers[j] = st.layers[j], st.layers[i]
        if self.edit(swap):
            self.item = j + 1

    def start_from(self, key: str) -> None:
        old = self.stage
        self.stage = STAGES[key].copy()
        self.undo_stack.append(old)
        self.item, self.row = 0, 0

    # ---------------------------------------------------------------- files
    def save(self) -> None:
        if self.path is None:
            name = self.stage.name.lower().replace(" ", "-") + ".json"
            pick_file(self.app, Path.cwd(), mode="save", name=name,
                      on_pick=lambda p: (setattr(self, "path", Path(p)), self.save()))
            return
        try:
            self.stage.save(self.path)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.saved = self.stage.to_data()
        self.app.toast(f"Saved {self.path.name}", "good", 2)

    def fight(self) -> None:
        """Fight the computer on the stage (leaving comes back here)."""
        from ..engine.versus import VersusScene
        scene = VersusScene(stage=self.stage, mode=self.mode, back=lambda _winner: self.app.pop(scene))
        self.app.push(scene)

    # ---------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        out = [Command("Save", self.save, key="ctrl+s", group="File"),
               Command("Undo", self.undo, key="ctrl+z", group="File", enabled=bool(self.undo_stack)),
               Command("Quit", lambda: self.app.quit(), key="q", group="File"),
               Command("Fight here", self.fight, key="f5", group="Layer"),
               Command("Remove the layer", self.remove, key="x", group="Layer", enabled=self.layer is not None),
               Command("Move it back", lambda: self.move(-1), key="[", group="Layer"),
               Command("Move it forward", lambda: self.move(1), key="]", group="Layer"),
               Command("New layer…", self.new_layer, key="n", group="Layer")]
        out += [Command(f"A {k}" if k != "hills" else "Hills", lambda k=k: self.add(k), group="Add") for k in KINDS]
        out += [Command(f"Start from {s.name}", lambda key=key: self.start_from(key), group="File")
                for key, s in STAGES.items()]
        return out

    def new_layer(self) -> None:
        from ..term import open_palette
        open_palette(self.app, lambda: [c for c in self.commands() if c.group == "Add"])

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("tab", "shift+tab"):
            self.pane = 1 - self.pane
            self.row = 0
        elif k in ("up", "down"):
            by = 1 if k == "down" else -1
            if self.pane == 0:
                self.item = (self.item + by) % (len(self.stage.layers) + 1)
                self.row = 0
            else:
                self.row = (min(self.row, len(self.names()) - 1) + by) % len(self.names())
        elif k in ("left", "right", "shift+left", "shift+right"):
            if self.pane == 0:
                self.pane = 1
            else:
                self.nudge(1 if k.endswith("right") else -1, shift="shift" in k)
        elif k == "enter":
            if self.pane == 0:
                self.pane, self.row = 1, 0
            else:
                self.enter()
        elif k in (",", "."):
            from ..engine.versus import VIEW
            self.ox = max(0.0, min(self.stage.width - VIEW, self.ox + (20 if k == "." else -20)))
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
        self.time += min(dt, 0.1)
        if self.chrome.update(dt) and self.app is not None:
            self.app.dirty = True

    # ----------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        from ..engine.fight import TRAINEE
        from ..engine.versus import VIEW
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = 36 if W >= 80 else 0
        s.text(0, 0, " " * W, "on #10141c")
        name = (self.path.name if self.path else self.stage.name) + (" *" if self.dirty else "")
        s.text(1, 0, f"Stage · {name} · {self.stage.width:g} wide · view at {self.ox:g}"[: W - 2],
               "#e0d0b0 on #10141c")
        rows = max(4, H - 3)
        c = PixelCanvas.for_cells(W - side, rows, self.mode, fill="#000000")
        view = min(self.stage.width, VIEW)
        k = c.width / view
        floor = c.height - 4
        self.stage.draw(c, self.ox, k, floor, self.time)
        art = TRAINEE.art                                  # a fighter, for the scale
        rows_ = art.frames["idle"]
        w, h = len(rows_[0]), len(rows_)
        x = (self.ox + view / 2 - self.ox) * k
        c.blit_scaled(int(x - w * k / 2), int(floor - h * k / c.aspect) + 1, rows_, art.palette, int(w * k),
                      int(h * k / c.aspect))
        c.draw(s, 0, 1)
        if side:
            self.draw_side(s, W - side + 1, 1, side - 2, H - 3)
        key_hints(s, H - 1, [("tab", "panes"), ("↑↓", "choose"), ("←→", "change"), (", .", "scroll"),
                             ("n", "add"), ("x", "remove"), ("[ ]", "order"), ("f5", "fight"), ("ctrl+s", "save"),
                             ("q", "quit")], 1)
        self.chrome.draw_tips(full)

    def draw_side(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        items = ["the stage"] + [_label(layer) for layer in self.stage.layers]
        s.text(x, y, "layers, back to front", "bold #ffd27a" if self.pane == 0 else "bold #a8a090")
        top = max(0, min(self.item - 4, len(items) - 8))
        for i, label in enumerate(items[top:top + 8]):
            on = top + i == self.item
            s.text(x, y + 1 + i, (("› " if on else "  ") + label)[:width],
                   ("bold #f0e0c0" if self.pane == 0 else "bold #c8c0b0") if on else "#a8a090")
        r = y + 10
        s.text(x, r, ("settings: " + items[self.item])[:width], "bold #ffd27a" if self.pane == 1 else "bold #a8a090")
        names = self.names()
        for i, name in enumerate(names[: max(0, height - 12)]):
            label, kind, _ = self.kind(name)
            v = self.get(name)
            on = self.pane == 1 and i == min(self.row, len(names) - 1)
            s.text(x, r + 1 + i, (("› " if on else "  ") + f"{label:<14}")[:width], "bold #f0e0c0" if on else "#c8c0b0")
            if kind == "colour":
                s.text(x + 16, r + 1 + i, "  ", f"on {v}")
                s.text(x + 19, r + 1 + i, str(v)[: max(0, width - 19)], "#c8c0b0")
            else:
                text = f"{v:g}" if isinstance(v, float) else str(v)
                s.text(x + 16, r + 1 + i, text[: max(0, width - 16)], "bold #ffd27a" if on else "#e0d0b0")


def _label(layer: Layer) -> str:
    what = layer.prop if layer.kind == "prop" else (layer.style if layer.kind == "band" and layer.style != "plain"
                                                    else "")
    return f"{layer.kind} {what} · depth {layer.depth:g}".replace("  ", " ")


__all__ = ["StageEditor"]
