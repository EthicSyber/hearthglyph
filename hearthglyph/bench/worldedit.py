"""The 3D level editor: the level from above, from the front and from the side, and in 3D, all at
once (:mod:`hearthglyph.engine.level3d`).

    hearthglyph worldedit                  # a new level
    hearthglyph worldedit keep.json        # a file of yours
    hearthglyph worldedit lantern-keep     # start from the sample

The yellow cross is where you are. tab goes round the four views, and the bar over the one you're in
says which way its keys go; ? explains it all. 1 to 9 and 0 choose what to put down, or n lists
everything. space puts down a thing, or one corner of a box and then the other.

With the mouse: click to go somewhere and choose what's there. Drag what's chosen to move it (in 3D
too), or its corners to stretch it; something big moves by its outline. Drag anywhere else to draw a
box, or to turn the 3D view. Drag with the right button to look along, and the wheel goes closer.

j k choose the item before or after · g moves the chosen one with the arrows · z stretches it ·
enter changes its settings · x removes · d makes a copy · [ ] how far each step goes · + - how
close · v one view fills the window · h takes the roofs off in 3D (all that's more than a step
above the cross) · F5 or p plays from the start · F6 from the cross · ctrl+s saves · ctrl+z undoes ·
f10 menus · q quits.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Mapping

from ..engine.level3d import (ARMOURY, BOXES, CHOICES, KINDS, LEVELS, SURFACES, Level3D, load_level3d, skin, value)
from ..engine.math3d import Vec3
from ..engine.render3d import Camera3D
from ..engine.shoot3d import play_level, show_marks
from ..engine.sky3d import SKIES
from ..engine.world3d import World3D
from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Mouse, Scene, Surface, alert, ask_text, confirm, key_hints, open_palette, pick_file
from ..term.buffer import Rect
from ..term.chrome import Chrome
from ..term.dialogs import Command
from ..term.pixels import PixelCanvas, pixel_mode

VIEWS = ("top", "front", "side", "3d")
#: For each flat view: which axis goes across, which goes up the screen (and which way), and which away.
AXES = {"top": (0, 2, 1, 1), "front": (0, 1, -1, 2), "side": (2, 1, -1, 0)}
#: What the number keys put down.
TOOLS = ("block", "room", "hole", "door", "ramp", "stairs", "lift", "prop", "lamp", "key")
#: How high a new box is, drawn from above without going up.
TALL = {"block": 3.0, "room": 4.0, "hole": 2.5, "door": 2.5, "ramp": 2.0, "stairs": 2.0, "lift": 0.25, "water": 0.5, "exit": 2.5, "note": 2.5}
COLORS = {"block": "#a89a84", "room": "#c8b898", "hole": "#e05a5a", "door": "#c08a4a", "ramp": "#8ab070", "stairs": "#70b0a0",
          "lift": "#5a9ae0", "water": "#3a7ad0", "exit": "#ffd040", "note": "#b080e0", "prop": "#60c060", "lamp": "#ffe080", "key": "#ffc030",
          "foe": "#ff5a4a", "weapon": "#e0e8f0", "supply": "#ff8ac0"}
STEPS = (0.1, 0.25, 0.5, 1.0, 2.0, 4.0)
SIDE = 30
#: What the arrows, and then , and . do in each view, for the bar over it.
WAYS_IN = {"top": ("←→ west east · ↑↓ north south · , . down up", "←→ W E  ↑↓ N S  , . down up", "←→↑↓ , ."),
           "front": ("←→ west east · ↑↓ up down · , . north south", "←→ W E  ↑↓ up dn  , . N S", "←→↑↓ , ."),
           "side": ("←→ north south · ↑↓ up down · , . east west", "←→ N S  ↑↓ up dn  , . E W", "←→↑↓ , ."),
           "3d": ("arrows turn it · + - closer further", "arrows turn · + - zoom", "")}
HELP = """These are four views of one level, and the yellow cross is the same place in each. Click a view or press tab to use it. The arrows move the cross; , and . move it away from you and nearer.

Add: a number chooses what (n lists it all), space puts it down. A box takes two presses, or drag one.

Move: click a thing, then drag it. Drag a corner to stretch it. Something big moves by its outline. Or g, then the arrows.

enter settings · x remove · ctrl+z undo · h roofs off · p play"""
#: How far above the cross things are left out of the 3D view, with the roofs off.
ABOVE = 2.0
HISTORY = 200
PICK, DIM, FAINT = "#ffe14a", "#8a98b0", "#4a4a5c"


class WorldEditor(Scene):
    """Edit a 3D level.

    :param level: a :class:`~hearthglyph.engine.level3d.Level3D`, one of
        :data:`~hearthglyph.engine.level3d.LEVELS` by name, a file (which needn't be there yet), or
        None for a new one
    :param play_with: ``fn(level, back=, mode=, start=)`` makes the scene that plays it, for a game of
        your own
    """
    animated = True
    mouse_moves = True
    # what there is to put down, and how it's shown: the model editor has its own
    kinds, boxes, choices, surfaces = KINDS, BOXES, CHOICES, SURFACES
    tools, tall, colors, steps = TOOLS, TALL, COLORS, STEPS
    title, help, above, least = "The 3D level editor", HELP, ABOVE, 0.1
    nearest = 0.04
    whole = "the level"
    keys = [("g", "move"), ("z", "stretch"), ("enter", "settings"), ("f5", "play"), ("x", "remove"), ("ctrl+s", "save"), ("q", "quit")]
    made, samples, extension = Level3D, LEVELS, ".json"
    load = staticmethod(load_level3d)
    value = staticmethod(value)

    def __init__(self, level: Any = None, mode: str | None = None, play_with: Callable[..., Any] = play_level):
        self.play_with = play_with
        self.path: Path | None = None
        self.trouble = ""
        if level is None:
            level = self.blank()
        elif not isinstance(level, self.made):
            if str(level) not in self.samples:
                self.path = Path(level)
            level = self.load(level) if self.path is None or self.path.exists() else self.blank(self.path.stem)
            if self.path is not None and isinstance(level, Level3D):
                level.folder = self.path.parent
        self.level: Level3D = level
        self.saved = level.to_data()
        self.mode = mode or pixel_mode()
        self.view = "top"
        self.only = False                                         # one view fills the window
        self.cut = False                                          # in 3D, leave out what's above the cross
        self.numbers: list[int] = []                              # the level's item for each of the 3D view's
        self.changes = 0
        self.canvases: dict[str, tuple[Any, PixelCanvas]] = {}
        self.kind = "block"
        self.brush: dict[str, Any] = {}                           # what new things are made with: surface, prop…
        self.chosen: int | None = None                            # an item's number; None: the level itself
        self.doing = "draw"                                       # or "move", "size"
        self.corner: Vec3 | None = None                           # the first corner of a box being drawn
        self.settings = False                                     # are the keys in the settings panel?
        self.row = 0
        self.step = 0.5
        self.at = self.home()
        self.middle = self.at                                     # what the views are centred on
        lo, hi = level.bounds
        self.close = max(0.1, min(1.0, max(hi.x - lo.x, (hi.z - lo.z) * 2, 12) / 34))     # units to a cell
        self.yaw, self.pitch, self.far = 30.0, 35.0, max(8.0, lo.distance(hi) * 0.7)
        self.t = 0.0
        self._own: tuple[Path, float, list[str]] | None = None      # the folder's models, and when it was looked in
        self.undo_stack: list[Level3D] = []
        self.rects: dict[str, Rect] = {}
        self._grab: dict[str, Any] | None = None                    # what the mouse has hold of
        self._pan: tuple[str, tuple[int, int], Vec3] | None = None
        self._drag: tuple[str, Vec3, tuple[int, int], Vec3] | None = None
        self.world: World3D = World3D()
        self.rebuild()
        self.chrome = Chrome(self.commands, order=["File", "Edit", "Put down", "View"], hide=["Things", "Surfaces"],
                             tools=[("Save", "↓"), ("Undo", "↶"), "|", ("Play", "▶"), ("Everything…", "+")])

    @staticmethod
    def blank(name: str = "A new level") -> Level3D:
        """Something to start on: a lawn."""
        return Level3D(name, items=[{"kind": "block", "low": [-10, -1, -10], "high": [10, 0, 10], "surface": "grass", "name": "ground"}],
                       start=(0, 0, 6, 0))

    # ---------------------------------------------------------------- state
    def home(self) -> Vec3:
        """Where the cross goes when nothing's chosen: the start."""
        return Vec3(*self.level.start[:3])

    def move_home(self, by: Vec3) -> None:
        """Move the start."""
        x, y, z, facing = self.level.start
        self.edit(lambda lv: setattr(lv, "start", (x + by.x, y + by.y, z + by.z, facing)))

    @property
    def dirty(self) -> bool:
        """Is there anything not saved?"""
        return self.level.to_data() != self.saved

    @property
    def item(self) -> dict[str, Any] | None:
        """The chosen item, or None (the level itself)."""
        return self.level.items[self.chosen] if self.chosen is not None else None

    def rebuild(self) -> None:
        """Make the 3D view's world again."""
        self.changes += 1
        shown = self.level.copy()
        self.numbers = list(range(len(shown.items)))
        if self.cut:
            over = self.at.y + self.above
            self.numbers = [i for i, item in enumerate(shown.items) if item.get("low", item.get("at"))[1] < over]
            shown.items = [shown.items[i] for i in self.numbers]
            for item in shown.items:
                if item["kind"] == "room" and item["high"][1] > over:
                    item["ceiling"] = "none"
        self.cut_at = self.at.y
        try:
            self.world, self.trouble = shown.build(), ""
            show_marks(self.world, kinds=self.level.armoury.kinds if self.world.marks else None)
        except HearthglyphException as e:
            self.trouble = str(e)
        self.renderer = self.level.renderer()
        self.renderer.fog = None                                  # seen from outside, haze only hides it

    def edit(self, fn: Callable[[Level3D], Any]) -> bool:
        """Change a copy of the level with ``fn``; if it isn't valid, say why and keep the old one.
        Undoable."""
        work = self.level.copy()
        try:
            fn(work)
            work.check()
        except (HearthglyphException, TypeError, ValueError) as e:
            self.say(str(e))
            return False
        if work.to_data() == self.level.to_data():
            return False
        self.undo_stack.append(self.level)
        del self.undo_stack[:-HISTORY]
        self.level = work
        self.rebuild()
        return True

    def undo(self) -> None:
        """Back one change."""
        if self.undo_stack:
            folder = getattr(self.level, "folder", None)
            self.level = self.undo_stack.pop()
            if folder is not None:
                self.level.folder = folder
            if self.chosen is not None and self.chosen >= len(self.level.items):
                self.chosen = None
            self.rebuild()

    def say(self, text: str) -> None:
        """A line about something that didn't work."""
        if getattr(self, "app", None) is not None:
            self.app.toast(text, "warn", 2.5)

    # ---------------------------------------------------------------- drawing things into it
    def choose(self, kind: str, **brush: Any) -> None:
        """What space puts down from now on."""
        if kind not in self.kinds:
            raise HearthValueError(f"no kind of thing called {kind!r}", hint=", ".join(self.kinds))
        self.kind, self.doing, self.corner, self.settings = kind, "draw", None, False
        self.brush.update(brush)

    def put(self) -> None:
        """Put down a thing where the cross is, or a corner of a box."""
        if self.kind not in self.boxes:
            says: dict[str, Any] = {"at": list(self.at)}
            if self.kind == "prop":
                says["prop"] = self.brush.get("prop", "barrel")
            elif self.kind in self.choices and self.kind in self.brush:     # a foe, a weapon, a supply
                says[self.kind] = self.brush[self.kind]
            self._add(says)
        elif self.corner is None:
            self.corner = self.at
        else:
            self.box(self.corner, self.at)
            self.corner = None

    def box(self, a: Vec3, b: Vec3) -> None:
        """Add a box of the kind chosen between two corners. Where they're level with each other
        it goes on up from there; where they're in line it's a step thick."""
        lo, hi = [min(p) for p in zip(a, b)], [max(p) for p in zip(a, b)]
        for i in range(3):
            if hi[i] - lo[i] < 1e-6:
                hi[i] = lo[i] + (self.tall.get(self.kind, 1.0) if i == 1 else max(self.step, self.least))
        says: dict[str, Any] = {"low": lo, "high": hi}
        if "surface" in self.kinds[self.kind] and "surface" in self.brush:
            says["surface"] = self.brush["surface"]
        self._add(says)

    def _add(self, says: Mapping[str, Any]) -> None:
        if self.edit(lambda lv: lv.add(self.kind, **says)):
            self.chosen = len(self.level.items) - 1
            self.row = 0

    def remove(self) -> None:
        """Take out the chosen item."""
        i = self.chosen
        if i is None:
            self.say("choose something first (click it, or j and k)")
        elif self.edit(lambda lv: lv.items.pop(i)):
            self.chosen = None
            self.doing = "draw"

    def duplicate(self) -> None:
        """Another of the chosen item, where the cross is, ready to move."""
        if self.item is None:
            self.say("choose something first (click it, or j and k)")
            return
        copy = dict(self.item)
        if self.edit(lambda lv: lv.items.append(copy)):
            self.chosen = len(self.level.items) - 1
            self.doing = "move"

    def shift(self, by: Vec3) -> None:
        """Move the chosen item (or the start), or stretch it if that's what's being done."""
        i = self.chosen
        if i is None:
            self.move_home(by)
            return

        def change(lv: Level3D) -> None:
            item = lv.items[i]
            if self.doing == "size" and "high" in item:
                new = Vec3(*item["high"]) + by
                if any(h - lo < self.least / 2 for h, lo in zip(new, item["low"])):
                    raise HearthValueError("it can't be any smaller that way")
                item["high"] = list(new)
            else:
                for k in ("low", "high", "at"):
                    if k in item:
                        item[k] = list(Vec3(*item[k]) + by)
        self.edit(change)

    def cycle(self, by: int) -> None:
        """Choose the next item, or the one before; the cross goes to it."""
        order: list[int | None] = [None, *range(len(self.level.items))]
        self.pick(order[(order.index(self.chosen) + by) % len(order)])

    def pick(self, i: int | None, go: bool = True) -> None:
        """Choose an item by number (None: the level itself, and its start)."""
        self.chosen, self.row, self.doing, self.corner = i, 0, "draw", None
        if go:
            if i is None:
                self.at = self.home()
            else:
                item = self.level.items[i]
                self.at = Vec3(*item["at"]) if "at" in item else Vec3(*item["low"]).lerp(item["high"], 0.5)
                self.at = Vec3(*(round(v, 3) for v in self.at))
            self.follow()

    # ---------------------------------------------------------------- settings
    def fields(self) -> list[str]:
        """What the settings panel lists for what's chosen."""
        item = self.item
        if item is None:
            return ["name", "sky", "light", "fog", "intro", "start x", "start y", "start z", "facing"]
        where = ["x", "y", "z", "wide", "high", "deep"] if "low" in item else ["x", "y", "z"]
        return [k for k in self.kinds[item["kind"]] if k not in ("low", "high", "at")] + where

    def get(self, name: str) -> Any:
        """A setting's value."""
        item, lv = self.item, self.level
        if item is None:
            if name in ("start x", "start y", "start z", "facing"):
                return lv.start[("start x", "start y", "start z", "facing").index(name)]
            return getattr(lv, name) if name != "light" or lv.light is not None else self.renderer.ambient
        if name in ("x", "y", "z") and name not in self.kinds[item["kind"]]:
            return (item.get("at") or item["low"])["xyz".index(name)]
        if name in ("wide", "high", "deep"):
            a = ("wide", "high", "deep").index(name)
            return round(item["high"][a] - item["low"][a], 4)
        return self.value(item, name)

    def set(self, name: str, new: Any) -> bool:
        """Change a setting; False if it wouldn't do."""
        i = self.chosen

        def change(lv: Level3D) -> None:
            if i is None:
                if name in ("start x", "start y", "start z", "facing"):
                    start = list(lv.start)
                    start[("start x", "start y", "start z", "facing").index(name)] = new % 360 if name == "facing" else new
                    lv.start = tuple(start)
                else:
                    setattr(lv, name, new)
                return
            item = lv.items[i]
            if name in ("x", "y", "z"):
                a = "xyz".index(name)
                by = new - (item.get("at") or item["low"])[a]
                for k in ("low", "high", "at"):
                    if k in item:
                        item[k][a] += by
            elif name in ("wide", "high", "deep"):
                a = ("wide", "high", "deep").index(name)
                if new < self.least / 2:
                    raise HearthValueError("it can't be any smaller that way")
                item["high"][a] = item["low"][a] + new
            else:
                item[name] = new
        return self.edit(change)

    def options(self, name: str) -> tuple[Any, ...] | None:
        """What a setting can be, when it's one of a few."""
        if self.item is None:
            return (*SKIES, "none") if name == "sky" else None
        if isinstance(self.get(name), bool):
            return (False, True)
        if name == "prop":
            return self.props()
        return self.fighting(name) if name in ("foe", "weapon") and name in self.choices else self.choices.get(name)

    def fighting(self, kind: str) -> tuple[str, ...]:
        """The level's choice of ``"foe"`` or ``"weapon"``: hearthglyph's and its armoury's."""
        try:
            arm = self.level.armoury
        except HearthglyphException:                                # the file's broken: building says so
            return self.choices[kind]
        there = arm.kinds if kind == "foe" else [n for n, w in arm.arms.items() if w.model]
        return (*self.choices[kind], *(n for n in there if n not in self.choices[kind]))

    def edit_armoury(self) -> None:
        """Open the level's weapons and enemies in their editor."""
        from .armouryedit import ArmouryEditor
        try:
            scene = ArmouryEditor(self.level.folder / ARMOURY, back=lambda: (self.app.pop(scene), self.rebuild()))
        except HearthglyphException as e:
            alert(self.app, "Couldn't open it", e.describe())
            return
        self.app.push(scene)

    def props(self) -> tuple[str, ...]:
        """Every prop there is: hearthglyph's, and the models in the level's folder."""
        folder = self.path.parent if self.path else self.level.folder
        own: list[str] = []
        if self._own and self._own[0] == folder and self.t - self._own[1] < 2:   # the menus ask every frame
            own = self._own[2]
        else:
            self._own = folder, self.t, own
            for f in sorted([*folder.glob("*.obj"), *folder.glob("models/*.obj")], key=lambda f: f.as_posix().lower()):
                own.append(f.relative_to(folder).as_posix())
        used = {self.value(i, "prop") for i in self.level.items if i["kind"] == "prop"} - {*own, *self.choices["prop"]}
        return (*self.choices["prop"], *own, *sorted(used))

    def bring(self) -> None:
        """Choose a model file to put down. One from another folder is copied beside the level."""
        def take(p: Path) -> None:
            folder = self.path.parent if self.path else self.level.folder
            try:
                name = p.resolve().relative_to(folder.resolve()).as_posix()
            except ValueError:
                there = folder / "models" / p.name
                name = there.relative_to(folder).as_posix()
                try:
                    data = p.read_bytes()
                    if there.exists() and there.read_bytes() != data:
                        alert(self.app, "Not copied", f"There's already a different {name} beside the level. Rename one of them.")
                        return
                    there.parent.mkdir(parents=True, exist_ok=True)
                    there.write_bytes(data)
                except OSError as e:
                    alert(self.app, "Couldn't copy it", str(e))
                    return
                self.app.toast(f"Copied to {name}", "info", 3)
            self.choose("prop", prop=name)
        pick_file(self.app, Path.cwd(), patterns=["*.obj"], on_pick=take)

    def edit_model(self) -> None:
        """Open the chosen prop's model in the model editor; the level shows what's saved there."""
        name = self.value(self.item, "prop") if self.item is not None and self.item["kind"] == "prop" else ""
        if not name.endswith(".obj"):
            self.say("choose a prop that's a model of yours first")
            return
        from .modeledit import ModelEditor
        try:
            scene = ModelEditor(self.level.folder / name, mode=self.mode, back=lambda: (self.app.pop(scene), self.rebuild()))
        except HearthglyphException as e:
            alert(self.app, "Couldn't open it", e.describe())
            return
        self.app.push(scene)

    def nudge(self, by: int, big: bool = False) -> None:
        """Change the setting under the marker by a step."""
        name = self.fields()[min(self.row, len(self.fields()) - 1)]
        now, options = self.get(name), self.options(name)
        if options:
            self.set(name, options[(options.index(now) + by) % len(options)])
        elif isinstance(now, (int, float)):
            amount = {"turn": 15, "facing": 15, "steps": 1, "scale": 0.1, "light": 0.05, "fog": 5, "strength": 0.1, "speed": 0.5,
                      "wait": 0.5, "thick": 0.1}.get(name, self.step) * (5 if big else 1)
            new = round(now + by * amount, 4)
            self.set(name, new % 360 if name == "turn" else max(0.0, min(1.0, new)) if name == "light" else new)
        else:
            self.type_in()

    def type_in(self) -> None:
        """Type the setting under the marker."""
        name = self.fields()[min(self.row, len(self.fields()) - 1)]
        now = self.get(name)
        if self.options(name):
            options = self.options(name) or ()
            if len(options) > 4:
                open_palette(self.app, [Command(str(o), lambda o=o: self.set(name, o)) for o in options])
            else:
                self.nudge(1)
            return

        def take(text: str) -> None:
            text = text.strip()
            if isinstance(now, (int, float)):
                try:
                    self.set(name, int(text) if isinstance(now, int) and name == "steps" else float(text))
                except ValueError:
                    self.say(f"not a number: {text!r}")
            else:
                self.set(name, text)
        about = {"color": "A colour to tint it, like #c03a2a, or nothing", "key": "The key it needs, or nothing",
                 "text": "What's said when someone walks in"}.get(name, f"Its {name}")
        ask_text(self.app, name.capitalize(), about, take, value=f"{now:g}" if isinstance(now, float) else str(now))

    # ---------------------------------------------------------------- files and playing
    def save(self) -> None:
        """Write the file, asking where the first time."""
        if self.path is None:
            pick_file(self.app, Path.cwd(), mode="save", name=self.level.name.lower().replace(" ", "-") + self.extension,
                      on_pick=lambda p: (setattr(self, "path", Path(p)), self.save()))
            return
        try:
            self.level.save(self.path)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.saved = self.level.to_data()
        self.app.toast(f"Saved {self.path.name}", "good", 2)

    def use(self, level: Level3D, path: Path | None) -> None:
        """Edit another level."""
        self.undo_stack.clear()
        self.level, self.path, self.saved = level, path, level.to_data()
        self.rebuild()
        self.pick(None)

    def open(self) -> None:
        """Choose a file to edit."""
        def take(p: Path) -> None:
            try:
                self.use(self.load(Path(p)), Path(p))
            except HearthglyphException as e:
                alert(self.app, "Couldn't open it", e.describe())
        self.unless_lost(lambda: pick_file(self.app, Path.cwd(), patterns=["*" + self.extension], on_pick=take))

    def unless_lost(self, fn: Callable[[], Any]) -> None:
        """Do something that would lose changes, asking first if there are any."""
        if self.dirty:
            confirm(self.app, "Not saved", "Lose the changes you haven't saved?", fn)
        else:
            fn()

    def play(self, here: bool = False) -> None:
        """Walk the level (esc comes back), from the start or from the cross."""
        try:
            scene = self.play_with(self.level, back=lambda: self.app.pop(scene), mode=self.mode,
                                start=(*self.at, self.yaw) if here else None)
        except HearthglyphException as e:
            alert(self.app, "It can't be played yet", e.describe())
            return
        self.app.push(scene)

    # ---------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        """Everything the menus and the palette offer."""
        some = self.chosen is not None
        out = [Command("New", lambda: self.unless_lost(lambda: self.use(self.blank(), None)), group="File"),
               Command("Open…", self.open, key="ctrl+o", group="File"), Command("Save", self.save, key="ctrl+s", group="File")]
        out += [Command(f"Start from {n}", lambda n=n: self.unless_lost(lambda: self.use(self.load(n), None)), group="File") for n in self.samples]
        out += [Command("Quit", lambda: self.unless_lost(self.app.quit), key="q", group="File"),
                Command("Undo", self.undo, key="ctrl+z", group="Edit", enabled=bool(self.undo_stack)),
                Command("Move it", lambda: self.work("move"), key="g", group="Edit"),
                Command("Stretch it", lambda: self.work("size"), key="z", group="Edit", enabled=some),
                Command("Change its settings", self.to_settings, key="enter", group="Edit"),
                Command("Copy it", self.duplicate, key="d", group="Edit", enabled=some),
                Command("Remove it", self.remove, key="x", group="Edit", enabled=some),
                Command("The item before", lambda: self.cycle(-1), key="j", group="Edit"),
                Command("The item after", lambda: self.cycle(1), key="k", group="Edit"),
                Command("Everything…", self.everything, key="n", group="Put down"),
                Command("A model of yours…", self.bring, group="Put down")]
        for i, k in enumerate((*self.tools, *(k for k in self.kinds if k not in self.tools))):
            out.append(Command(k.capitalize(), lambda k=k: self.choose(k), key=str((i + 1) % 10) if i < 10 else "", group="Put down",
                               checked=self.kind == k, radio=True))
        out += [Command("Play", self.play, key="f5", group="View"), Command("Play from the cross", lambda: self.play(True), key="f6", group="View"),
                Command("How it works", self.explain, key="?", group="View"),
                Command("One view or four", self.one_view, key="v", group="View"),
                Command("Roofs off in 3D", self.roofs, key="h", group="View", checked=self.cut),
                Command("Closer", lambda: self.zoom(True), key="+", group="View"), Command("Further", lambda: self.zoom(False), key="-", group="View"),
                Command("Smaller steps", lambda: self.finer(-1), key="[", group="View"), Command("Bigger steps", lambda: self.finer(1), key="]", group="View")]
        out += [Command(f"Put down: {p.replace('_', ' ')}", lambda p=p: self.choose("prop", prop=p), group="Things") for p in self.props()]
        out += [Command(f"Put down: {c}", lambda k=k, c=c: self.choose(k, **{k: c}), hint=k, group="Things")
                for k in ("foe", "weapon", "supply") if k in self.kinds for c in (self.choices[k] if k == "supply" else self.fighting(k))]
        if "foe" in self.kinds:
            out.append(Command("Weapons and enemies…", self.edit_armoury, key="ctrl+e", group="Edit"))
        out += [Command("Change this model…", self.edit_model, group="Edit", enabled=self.item is not None and str(self.item.get("prop", "")).endswith(".obj"))]
        out += [Command(f"Surface: {s.replace('_', ' ')}", lambda s=s: self.face(s), group="Surfaces") for s in self.surfaces]
        return out

    def everything(self) -> None:
        """A list to search of all there is to put down, and the surfaces."""
        open_palette(self.app, lambda: [c for c in self.commands() if c.group in ("Put down", "Things", "Surfaces") and c.key != "n"])

    def face(self, surface: str) -> None:
        """Face the chosen item with a surface, and new things from now on."""
        self.brush["surface"] = surface
        if self.item is not None and "surface" in self.kinds[self.item["kind"]]:
            self.set("surface", surface)

    def work(self, doing: str) -> None:
        """The arrows move or stretch the chosen item, or go back to moving the cross."""
        self.doing = "draw" if self.doing == doing else doing
        self.corner, self.settings = None, False

    def to_settings(self) -> None:
        """The keys go to the settings panel."""
        self.settings, self.doing, self.corner = True, "draw", None

    def one_view(self) -> None:
        """This view alone, or all four."""
        self.only = not self.only

    def explain(self) -> None:
        """Say how to get about."""
        alert(self.app, self.title, self.help)

    def roofs(self) -> None:
        """In 3D, leave out what's above the cross, or put it back."""
        self.cut = not self.cut
        self.rebuild()

    def finer(self, by: int) -> None:
        """A smaller or bigger step."""
        i = min(range(len(self.steps)), key=lambda i: abs(self.steps[i] - self.step))
        self.step = self.steps[max(0, min(len(self.steps) - 1, i + by))]

    def zoom(self, closer: bool) -> None:
        """Closer or further, in the view you're in."""
        k = 1 / 1.2 if closer else 1.2
        if self.view == "3d":
            self.far = max(self.nearest * 25, min(200.0, self.far * k))
        else:
            self.close = max(self.nearest, min(4.0, self.close * k))

    def go(self, across: int, up: int, away: int, times: int = 1) -> None:
        """Move the cross (or what's being moved) by steps in the view you're in."""
        a, b, way, c = AXES.get(self.view, AXES["top"])
        by = [0.0, 0.0, 0.0]
        by[a] += across * self.step * times
        by[b] += -up * way * self.step * times
        by[c] += away * (-1 if c == 0 else 1) * self.step * times
        if self.doing != "draw":
            self.shift(Vec3(*by))
        self.at = Vec3(*(round(v, 4) + 0.0 for v in self.at + by))
        self.follow()

    def follow(self) -> None:
        """Keep the cross in sight in every flat view."""
        mid = list(self.middle)
        for name, r in self.rects.items():
            if name in AXES:
                a, b, _, _ = AXES[name]
                for axis, half in ((a, r.w * self.close * 0.42), (b, r.h * self.close * 2 * 0.4)):
                    mid[axis] = max(self.at[axis] - half, min(self.at[axis] + half, mid[axis]))
        self.middle = Vec3(*mid) if self.rects else self.at

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if isinstance(ev, Mouse):
            return self.mouse(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if self.settings:
            return self.settings_key(k)
        base, big = k.replace("shift+", ""), k.startswith("shift+")
        if base in ("left", "right", "up", "down"):
            x, y = {"left": (-1, 0), "right": (1, 0), "up": (0, 1), "down": (0, -1)}[base]
            if self.view == "3d" and self.doing == "draw":
                self.yaw = (self.yaw - x * 10) % 360
                self.pitch = max(-89.0, min(89.0, self.pitch + y * 6))
            else:
                self.go(x, y, 0, 4 if big else 1)
        elif k in (",", ".", "<", ">", "pageup", "pagedown"):
            self.go(0, 0, 1 if k in (".", ">", "pageup") else -1, 4 if k in "<>" else 1)
        elif k in ("tab", "shift+tab"):
            self.view = VIEWS[(VIEWS.index(self.view) + (1 if k == "tab" else -1)) % 4]
        elif k == "space":
            if self.doing != "draw":
                self.doing = "draw"
            else:
                self.put()
        elif k == "escape":
            if self.corner is not None or self.doing != "draw":
                self.corner, self.doing = None, "draw"
            elif self.chosen is not None:
                self.pick(None, go=False)
            else:
                self.unless_lost(self.app.quit)
        elif k == "=":
            self.zoom(True)
        elif k == "p":
            self.play()
        elif k == "ctrl+z":                                       # even with nothing left to undo
            self.undo()
        elif k == "ctrl+p":
            open_palette(self.app, self.commands)
        else:
            for c in self.commands():
                if c.key == k and c.enabled:
                    c.action()
                    return True
            return False
        return True

    def settings_key(self, k: str) -> bool:
        """Keys while the settings panel has them."""
        n = len(self.fields())
        if k in ("up", "down"):
            self.row = (min(self.row, n - 1) + (1 if k == "down" else -1)) % n
        elif k in ("left", "right", "shift+left", "shift+right"):
            self.nudge(1 if k.endswith("right") else -1, "shift" in k)
        elif k == "enter":
            self.type_in()
        elif k in ("escape", "tab", "q"):
            self.settings = False
        elif k in ("j", "k"):
            self.cycle(1 if k == "k" else -1)
        else:
            for c in self.commands():
                if c.key == k and c.enabled and k in ("ctrl+s", "ctrl+z", "f5", "f6", "x"):
                    c.action()
                    return True
            return False
        return True

    def place(self, view: str, x: int, y: int, snap: bool = True) -> Vec3:
        """The point in the world under a cell of a flat view, as deep as the cross."""
        r = self.rects[view]
        a, b, way, _ = AXES[view]
        out = list(self.at)
        out[a] = self.middle[a] + (x + 0.5 - r.x - r.w / 2) * self.close
        out[b] = self.middle[b] + (y + 0.5 - r.y - r.h / 2) * self.close * 2 * way
        return Vec3(*(round(round(v / self.step) * self.step, 4) + 0.0 for v in out)) if snap else Vec3(*out)

    def look(self, x: int, y: int) -> tuple[Vec3, Vec3]:
        """The eye of the 3D view, and the way it looks through a cell."""
        r = self.rects["3d"]
        cam = self.camera()
        right, up, ahead = cam.axes()
        k = math.tan(math.radians(cam.fov) / 2)
        return Vec3(*cam.position), ahead + right * (k * ((x + 0.5 - r.x) * 2 / r.w - 1)) + up * (k * (1 - (y + 0.5 - r.y) * 2 / r.h) * r.h * 2 / r.w)

    def under(self, view: str, x: int, y: int) -> int | None:
        """The item to choose at a cell: in a flat view the smallest there, in 3D the nearest."""
        if view == "3d":
            start, way = self.look(x, y)
            t = self.world.ray(start, way, 500)
            n = t.block.data.get("item") if t.block else None
            return self.numbers[n] if n is not None and n < len(self.numbers) else None
        p = self.place(view, x, y, snap=False)
        a, b, _, _ = AXES[view]
        slack = (self.close * 0.6, self.close * 1.1)
        best: tuple[float, int] | None = None
        for i, item in enumerate(self.level.items):
            lo, hi = item.get("low", item.get("at")), item.get("high", item.get("at"))
            if all(lo[n] - s <= p[n] <= hi[n] + s for n, s in zip((a, b), slack)):
                size = (hi[a] - lo[a]) * (hi[b] - lo[b])
                if best is None or size <= best[0]:
                    best = size, i
        return best[1] if best else None

    def cells(self, view: str, item: Mapping[str, Any]) -> tuple[float, float, float, float]:
        """The cells an item covers in a flat view: left, top, right, bottom."""
        r = self.rects[view]
        a, b, way, _ = AXES[view]
        lo, hi = item.get("low", item.get("at")), item.get("high", item.get("at"))
        xs = sorted(r.x + r.w / 2 + (p[a] - self.middle[a]) / self.close - 0.5 for p in (lo, hi))
        ys = sorted(r.y + r.h / 2 + (p[b] - self.middle[b]) * way / self.close / 2 - 0.5 for p in (lo, hi))
        return xs[0], ys[0], xs[1], ys[1]

    def grip(self, view: str, x: int, y: int) -> tuple[int, tuple[int, int] | None] | None:
        """What a drag from a cell takes hold of: an item's number, and which corner (-1 or 1 each
        way) or None for the whole of it. None if it's nothing, so the drag draws or turns."""
        i = self.under(view, x, y)
        if self.doing != "draw" or self.corner is not None:
            return None
        if i is not None and "at" in self.level.items[i]:              # things come along at once
            return i, None
        if self.item is None or "low" not in self.item:
            return None
        if view == "3d":
            lo, hi = self.level.bounds
            size = Vec3(*self.item["high"]) - self.item["low"]
            return (i, None) if i == self.chosen and size.x * size.z < (hi.x - lo.x) * (hi.z - lo.z) / 4 else None   # type: ignore[return-value]
        left, top, right, bottom = self.cells(view, self.item)
        if not (left - 1 <= x <= right + 1 and top - 1 <= y <= bottom + 1):
            return None
        if right - left >= 4 and bottom - top >= 2:                    # room for corners as well as a middle
            across = -1 if abs(x - left) <= 1 else 1 if abs(x - right) <= 1 else 0
            down = -1 if abs(y - top) <= 0.8 else 1 if abs(y - bottom) <= 0.8 else 0
            if across and down:
                return self.chosen, (across, down)                     # type: ignore[return-value]
        r = self.rects[view]
        edge = min(abs(x - left), abs(x - right)) <= 0.8 or min(abs(y - top), abs(y - bottom)) <= 0.6
        if edge or (i == self.chosen and (right - left) * (bottom - top) < r.w * r.h / 4):
            return self.chosen, None                                   # type: ignore[return-value]
        return None

    def on_floor(self, x: int, y: int, height: float) -> Vec3 | None:
        """Where a cell of the 3D view meets the level plane at a height."""
        start, way = self.look(x, y)
        if abs(way.y) < 1e-6 or (height - start.y) / way.y <= 0:
            return None
        return start + way * ((height - start.y) / way.y)

    def drag_grip(self, x: int, y: int) -> None:
        """Move or stretch what the mouse has hold of to a cell; one undo for the whole drag."""
        g = self._grab
        assert g is not None
        if g["view"] == "3d":
            now = self.on_floor(x, y, g["first"].y)
            by = (now - g["first"]) if now is not None else g["by"]
            by = Vec3(*(round(round(v / self.step) * self.step, 4) + 0.0 for v in by))
        else:
            by = self.place(g["view"], x, y) - g["first"]
        if by == g["by"]:
            return
        if g["level"] is not self.level:                               # from where it was, not from here
            self.level = self.undo_stack.pop()
        g["by"] = by
        i, corner = g["item"], g["corner"]
        self.chosen = i

        def change(lv: Level3D) -> None:
            item = lv.items[i]
            if corner is None:
                for k in ("low", "high", "at"):
                    if k in item:
                        item[k] = [round(v, 4) for v in Vec3(*item[k]) + by]
                return
            a, b, way, _ = AXES[g["view"]]
            for axis, end in ((a, corner[0]), (b, corner[1] * way)):
                if end > 0:
                    item["high"][axis] = round(max(item["high"][axis] + by[axis], item["low"][axis] + self.least), 4)
                else:
                    item["low"][axis] = round(min(item["low"][axis] + by[axis], item["high"][axis] - self.least), 4)
        if not self.edit(change):
            self.rebuild()
        self.at = Vec3(*(round(v, 4) + 0.0 for v in g["at"] + by))

    def mouse(self, ev: Mouse) -> bool:
        """Clicks go somewhere and choose; drags draw, move, stretch or turn; the wheel goes closer."""
        view = next((n for n, r in self.rects.items() if r.contains(ev.x, ev.y)), None)
        if ev.action == "press" and ev.button == "right" and view:
            self.view = view
            self._pan = view, (ev.x, ev.y), self.middle
            return True
        if self._pan and ev.action in ("drag", "release"):
            name, (x, y), middle = self._pan
            if name == "3d":
                self.yaw, self.pitch = (self.yaw - (ev.x - x) * 3) % 360, max(-89.0, min(89.0, self.pitch + (ev.y - y) * 5))
                self._pan = name, (ev.x, ev.y), middle
            else:
                a, b, way, _ = AXES[name]
                to = list(middle)
                to[a] -= (ev.x - x) * self.close
                to[b] -= (ev.y - y) * self.close * 2 * way
                self.middle = Vec3(*to)
            if ev.action == "release":
                self._pan = None
            return True
        if self._grab and ev.action in ("drag", "release"):
            if (ev.x, ev.y) != self._grab["cell"]:
                self._grab["cell"] = None
            if self._grab["cell"] is None:
                self.drag_grip(ev.x, ev.y)
            if ev.action == "release":
                grab, self._grab = self._grab, None
                if grab["cell"] is not None:                           # only a click
                    if grab["view"] != "3d":
                        self.at = self.place(grab["view"], ev.x, ev.y)
                    self.pick(self.under(grab["view"], ev.x, ev.y), go=grab["view"] == "3d")
            return True
        if ev.action in ("scroll_up", "scroll_down") and view:
            self.view = view
            self.zoom(ev.action == "scroll_up")
        elif ev.action == "press" and ev.button == "left" and view:
            self.view, self.settings = view, False
            grip = self.grip(view, ev.x, ev.y)
            if grip is not None:
                item = self.level.items[grip[0]]
                floor = item["at"][1] if "at" in item else item["low"][1]
                first = self.on_floor(ev.x, ev.y, floor) if view == "3d" else self.place(view, ev.x, ev.y)
                if first is not None:
                    self._grab = {"view": view, "item": grip[0], "corner": grip[1], "first": first, "by": Vec3(0, 0, 0), "cell": (ev.x, ev.y),
                                  "level": self.level, "at": Vec3(*item["at"]) if "at" in item else Vec3(*item["low"]).lerp(item["high"], 0.5)}
                    return True
            if view == "3d":
                self._drag = (view, Vec3(self.yaw, self.pitch, 0), (ev.x, ev.y), self.at)
            else:
                self.at = self.place(view, ev.x, ev.y)
                self._drag = (view, self.at, (ev.x, ev.y), self.at)
        elif ev.action == "drag" and self._drag:
            name, first, (x, y), was = self._drag
            if name == "3d":
                self.yaw, self.pitch = (first.x - (ev.x - x) * 3) % 360, max(-89.0, min(89.0, first.y + (ev.y - y) * 5))
                return True
            now = self.place(name, ev.x, ev.y)
            if self.doing != "draw":
                if now != self.at:
                    self.shift(now - self.at)
            elif self.kind in self.boxes and now != first:
                self.corner = first
            self.at = now
        elif ev.action == "release" and self._drag:
            name, first, (x, y), _ = self._drag
            self._drag = None
            if self.corner is not None and name != "3d" and self.at != first:
                self.box(self.corner, self.at)
                self.corner = None
            elif (ev.x, ev.y) == (x, y) and self.doing == "draw" and self.corner is None:
                self.pick(self.under(name, x, y), go=name == "3d")
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        self.t += min(dt, 0.1)
        for a in self.world.actors:
            a.update(min(dt, 0.1))
        if self.chrome.update(dt) and self.app is not None:
            self.app.dirty = True

    # ---------------------------------------------------------------- drawing
    def camera(self) -> Camera3D:
        """The 3D view's: going round the middle of things."""
        lo, hi = self.level.bounds
        focus = self.at if self.only or self.far < lo.distance(hi) * 0.5 else lo.lerp(hi, 0.5)
        return Camera3D(fov=60).orbit(focus, self.far, self.yaw, self.pitch)

    def draw(self, s: Surface) -> None:
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = SIDE if W >= 76 else 0
        s.text(0, 0, " " * W, "on #10141c")
        name = (self.path.name if self.path else self.level.name) + (" *" if self.dirty else "")
        s.text(1, 0, f"{name} · {self.task()} · at {self.at.x:g}, {self.at.y:g}, {self.at.z:g} · steps of {self.step:g}"[: W - 2], "#e0d0b0 on #10141c")
        area_w, area_h = W - side, max(2, H - 2)
        ox, oy = s.to_abs(0, 0)
        if self.only or area_w < 40 or area_h < 12:
            places = {self.view: (0, 1, area_w, area_h)}
        else:
            w, h = area_w // 2, area_h // 2
            places = {"top": (0, 1, w, h), "3d": (w, 1, area_w - w, h), "front": (0, 1 + h, w, area_h - h), "side": (w, 1 + h, area_w - w, area_h - h)}
        self.rects = {n: Rect(ox + x, oy + y + 1, w, max(1, h - 1)) for n, (x, y, w, h) in places.items()}
        for n, (x, y, w, h) in places.items():
            on = n == self.view and not self.settings
            label = {"top": "top (north is up)", "front": "front (looking north)", "side": "side (looking east)", "3d": "3D"}[n] if n != self.view or w > 80 else n.upper() if n == "3d" else n
            if on and self.doing == "draw":
                label += next(("  " + t for t in WAYS_IN[n] if len(label) + len(t) + 3 <= w), "")
            s.text(x, y, f" {label}".ljust(w)[:w], "bold #10141c on #e0b060" if on else "#a8a090 on #1c2030")
            self.draw_view(s.sub(x, y + 1, w, max(1, h - 1)), n)
        if side:
            self.draw_side(s.sub(W - side, 1, side, H - 2))
        key_hints(s, H - 1, self.hints(), 1)
        self.chrome.draw_tips(full)

    def task(self) -> str:
        """What's being done, for the line at the top."""
        return {"move": "moving", "size": "stretching"}.get(self.doing) or \
            (f"drawing a {self.kind}: space for the other corner" if self.corner is not None else f"putting down: {self.label()}")

    def label(self) -> str:
        """What space puts down, in words."""
        if self.kind == "prop":
            return self.brush.get("prop", "barrel").replace("_", " ")
        if self.kind in self.choices:
            return self.brush.get(self.kind, self.kinds[self.kind][self.kind])
        s = self.brush.get("surface") if "surface" in self.kinds[self.kind] else None
        return self.kind + (f" of {s.replace('_', ' ')}" if s else "")

    def showing(self) -> tuple[Any, ...]:
        """Anything more that changes the views, for an editor with more to show."""
        return ()

    def hints(self) -> list[tuple[str, str]]:
        """The keys along the bottom."""
        if self.settings:
            return [("↑↓", "choose"), ("←→", "change"), ("enter", "type"), ("esc", "back")]
        return [("?", "help"), ("tab", "views"), ("1–0", "kind"), ("n", "all"), ("space", "put"), *self.keys]

    def draw_view(self, s: Surface, name: str) -> None:
        """One of the four."""
        now = (s.width, s.height, self.changes, self.at, self.chosen, self.corner, *self.showing(),
               *((self.yaw, self.pitch, self.far, self.only, int(self.t * 10)) if name == "3d" else (self.middle, self.close, name == self.view)))
        was = self.canvases.get(name)
        if was is None or was[0] != now:                               # drawn again only when it would differ
            c = PixelCanvas.for_cells(s.width, s.height, self.mode, fill="#14121c")
            if name == "3d":
                self.draw_3d(c)
            else:
                self.draw_flat(c, name)
            self.canvases[name] = now, c
        self.canvases[name][1].draw(s)

    def draw_flat(self, c: PixelCanvas, name: str) -> None:
        """The level from one side: outlines, brighter where they reach the cross's depth."""
        a, b, way, deep = AXES[name]
        per = c.width / (max(1, self.rects[name].w) * self.close)         # canvas pixels to a unit
        down = per / c.aspect

        def spot(p: Any) -> tuple[int, int]:
            return round(c.width / 2 + (p[a] - self.middle[a]) * per), round(c.height / 2 + (p[b] - self.middle[b]) * way * down)
        gap = next((g for g in (0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 50) if g * per >= 9), 100)
        for axis, n, one, line in ((a, c.width, per, True), (b, c.height, down, False)):       # a grid, the middle lines brighter
            first = math.ceil((self.middle[axis] - n / 2 / one) / gap)
            for i in range(first, first + int(n / one / gap) + 2):
                p = [0.0, 0.0, 0.0]
                p[axis] = i * gap
                x, y = spot(p)
                shade = "#34304a" if i == 0 else "#201d2c"
                if line:
                    c.line(x, 0, x, c.height - 1, shade)
                else:
                    c.line(0, y, c.width - 1, y, shade)
        order = sorted(range(len(self.level.items)), key=lambda i: (i == self.chosen, self.level.items[i]["kind"] not in self.boxes))
        for i in order:
            item = self.level.items[i]
            here = item.get("low", item.get("at"))[deep] - 1e-6 <= self.at[deep] <= item.get("high", item.get("at"))[deep] + 1e-6
            color = PICK if i == self.chosen else self.colors[item["kind"]] if here else FAINT
            if "at" in item:
                x, y = spot(item["at"])
                c.circle(x, y, max(1, min(4, round(0.35 * per))), color, fill=True)
                if item["kind"] == "foe" and name == "top":             # the way it faces
                    turn = math.radians(self.value(item, "turn"))
                    c.line(x, y, x + round(math.sin(turn) * 7), y + round(math.cos(turn) * 7 / c.aspect), color)
                continue
            (x0, y0), (x1, y1) = spot(item["low"]), spot(item["high"])
            self.outline(c, item, (x0, y0, x1, y1), spot, color, i == self.chosen)
            if i == self.chosen and abs(x1 - x0) >= 11 and abs(y1 - y0) >= 7:       # corners to take hold of
                for cx, cy in ((x0, y0), (x1, y0), (x0, y1), (x1, y1)):
                    c.rect(cx - 1, cy - 1, 3, 3, "#ffffff", fill=True)
            if item["kind"] in ("ramp", "stairs") and name == "top":      # an arrow the way it goes up
                mx, my = (x0 + x1) // 2, (y0 + y1) // 2
                dx, dy = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}[self.value(item, "up")]
                far = max(2, round(per * 0.8))
                c.line(mx - dx * far, my - round(dy * far / c.aspect), mx + dx * far, my + round(dy * far / c.aspect), color)
                c.circle(mx + dx * far, my + round(dy * far / c.aspect), 1, color, fill=True)
        self.draw_home(c, name, spot)
        x, y = spot(self.at)
        if self.corner is not None:
            x0, y0 = spot(self.corner)
            c.rect(min(x, x0), min(y, y0), abs(x - x0) + 1, abs(y - y0) + 1, "#ffffff")
        arm = 5 if name == self.view else 3
        c.line(x - arm, y, x + arm, y, PICK)
        c.line(x, y - round(arm / c.aspect) - 1, x, y + round(arm / c.aspect) + 1, PICK)

    def outline(self, c: PixelCanvas, item: Mapping[str, Any], box: tuple[int, int, int, int], spot: Callable[[Any], tuple[int, int]],
                color: str, chosen: bool) -> None:
        """A box in a flat view."""
        x0, y0, x1, y1 = box
        c.rect(min(x0, x1), min(y0, y1), abs(x1 - x0) + 1, abs(y1 - y0) + 1, color)

    def draw_home(self, c: PixelCanvas, name: str, spot: Callable[[Any], tuple[int, int]]) -> None:
        """Where you begin, and the way you face."""
        a, b, way, _ = AXES[name]
        x, y = spot(self.level.start)
        c.circle(x, y, 2, "#50e0ff", fill=True)
        facing = math.radians(self.level.start[3])
        look = Vec3(math.sin(facing), 0, -math.cos(facing))
        c.line(x, y, x + round(look[a] * 6), y + round(look[b] * way * 6 / c.aspect), "#50e0ff")

    def draw_3d(self, c: PixelCanvas) -> None:
        """The level as it will look, with lines round what's chosen."""
        if self.cut and self.cut_at != self.at.y:
            self.rebuild()
        cam = self.camera()
        self.world.draw(self.renderer, c, cam, t=self.t)
        boxes = []
        item = self.item
        if item is not None:
            lo, hi = (Vec3(*item["low"]), Vec3(*item["high"])) if "low" in item else (Vec3(*item["at"]) - (0.4, 0, 0.4), Vec3(*item["at"]) + (0.4, 1, 0.4))
            boxes.append((lo, hi, PICK))
        if self.corner is not None:
            boxes.append((Vec3(*map(min, self.corner, self.at)), Vec3(*map(max, self.corner, self.at)), "#ffffff"))
        for other in self.level.items:                                 # what can't otherwise be seen
            if other["kind"] in ("note", "lamp") and other is not item:
                p = Vec3(*other.get("at", other.get("low")))
                boxes.append((p - (0.15, 0.15, 0.15), p + (0.15, 0.15, 0.15), self.colors[other["kind"]]))
        lines = []
        for lo, hi, color in boxes:
            v = [Vec3(x, y, z) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
            seen = [p for p in (cam.project(c, q) for q in v) if p]
            if color == PICK and len(seen) == 8:
                xs, ys = [p[0] for p in seen], [p[1] for p in seen]
                if max(xs) - min(xs) < 24:                             # too small for all its edges: a frame round it
                    left, top = round(min(xs)) - 2, round(min(ys)) - 2
                    c.rect(left, top, round(max(xs)) - left + 3, round(max(ys)) - top + 3, PICK)
                    continue
            lines += [(v[i], v[j], color) for i in range(8) for j in range(i + 1, 8) if bin(i ^ j).count("1") == 1]
        k = self.far * 0.03
        for axis in ((k, 0, 0), (0, k, 0), (0, 0, k)) if item is None or self.corner is not None else ():
            lines.append((self.at - axis, self.at + axis, PICK))
        for a, b, color in lines:
            p, q = cam.project(c, a), cam.project(c, b)
            if p and q and all(-2000 < n < 4000 for n in (*p[:2], *q[:2])):
                c.line(p[0], p[1], q[0], q[1], color)

    def draw_side(self, s: Surface) -> None:
        """The settings of what's chosen."""
        W, H = s.width, s.height
        for y in range(H):
            s.text(0, y, " " * W, "on #161320")
        item = self.item
        head = self.whole if item is None else f"{self.chosen + 1} of {len(self.level.items)}: {item['kind']}"   # type: ignore[operator]
        s.text(1, 0, head[: W - 2], "bold #ffd27a on #161320" if self.settings else "bold #a8a090 on #161320")
        names = self.fields()
        row = min(self.row, len(names) - 1)
        for i, name in enumerate(names[: H - 2]):
            v = self.get(name)
            on = self.settings and i == row
            text = "yes" if v is True else "no" if v is False else f"{v:g}" if isinstance(v, (int, float)) else str(v).replace("_", " ")
            if not text:
                text = "·"
            s.text(1, i + 1, f"{'›' if on else ' '} {name:<9}", "bold #f0e0c0 on #161320" if on else f"{DIM} on #161320")
            s.text(13, i + 1, text[: W - 14], "bold #ffd27a on #161320" if on else "#e0d0b0 on #161320")
        y = len(names) + 2
        if item is not None and "surface" in self.kinds[item["kind"]] and y + 5 < H:      # a look at the surface
            c = PixelCanvas.for_cells(W - 4, 4, self.mode)
            t = self.skin_of(item)
            for py in range(c.height):
                for px in range(c.width):
                    c.set(px, py, t.grid[int(py * c.aspect) % t.height][px % t.width])
            c.draw(s, 2, y)
            y += 5
        for n in self.notes():
            if y < H:
                s.text(1, y, n[: W - 2], "#ff9a70 on #161320" if n.startswith("!") else f"{DIM} on #161320")
                y += 1

    def skin_of(self, item: Mapping[str, Any]) -> Any:
        """The texture an item's faced with."""
        return skin(self.value(item, "surface"), item.get("color", ""))

    def notes(self) -> list[str]:
        """What to say under the settings: a line each, those starting ! being things to put right."""
        notes = [self.trouble] if self.trouble else []
        kinds = [i["kind"] for i in self.level.items]
        if "exit" not in kinds:
            notes.append("no way out yet")
        wanted = {i["key"] for i in self.level.items if i["kind"] == "door" and i.get("key")}
        missing = wanted - {self.value(i, "name") for i in self.level.items if i["kind"] == "key"}
        if missing:
            notes.append(f"no {min(missing)} key for its door")
        return [f"! {n}" for n in notes]


__all__ = ["WorldEditor", "TOOLS", "VIEWS"]
