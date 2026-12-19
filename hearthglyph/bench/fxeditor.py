"""The FX editor: build what an ability looks like, phase by phase, and watch it as you go.

    hearthglyph fxedit [FILE.json]

The timeline on the left is the ability's phases and their cues (particles, a projectile, a
beam, shake, hit-stop, flashes, tints, sounds, events). The inspector below the stage edits the
one chosen. Space plays it from a caster (@) to a target (W).

Timeline: ↑↓ choose · a adds a cue to the phase · n adds a phase · x removes · [ ] move it ·
enter or tab to the inspector. Inspector: ↑↓ choose · ←→ change · enter types or picks ·
tab back. Anywhere: space plays · l loops · m sound · ctrl+z undo · ctrl+s save ·
ctrl+o open · ctrl+n new · ctrl+p everything (start from fire bolt, ice beam...) · c copies the
Python · q quits.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from ..term import Command, Key, Rect, Scene, Surface, alert, ask_text, confirm, key_hints, open_palette, panel, \
    pick_file
from ..term import current_theme as theme
from ..term.abilityfx import CUE_KINDS, ELEMENT_FX, KINDS, PLACES, AbilityFX, Cast, Phase
from ..term.chrome import Chrome
from ..term.motion import Flash, HitStop, Shake
from ..term.particles import BEHAVIOURS, PRESETS, SHAPES, ParticleSystem
from ..term.sound import SOUNDS, TUNES, Player
from ..term.store import atomic_write
from ..term.width import truncate

#: A new cue of each kind, as it starts out.
NEW_CUES: dict[str, dict] = {
    "particles": {"particles": "spark", "at": "target"},
    "projectile": {"projectile": {"glyph": "●", "color": "#ffcf5a", "speed": 30, "arc": 1.5}},
    "beam": {"beam": {"colors": ["#ffffff", "#8ac8ff"]}},
    "shake": {"shake": 0.3},
    "hitstop": {"hitstop": 0.05},
    "flash": {"flash": {"who": "target", "color": "#ffffff", "seconds": 0.15}},
    "tint": {"tint": {"who": "target", "color": "#6ab8ff", "seconds": 1.0}},
    "sound": {"sound": "zap"},
    "event": {"event": "hit"},
}
#: Settings to start a behaviour or shape from, when one is added.
NEW_BEHAVIOURS: dict[str, dict] = {
    "Gravity": {"strength": 12}, "Drag": {"amount": 1.5}, "Wind": {"x": 6, "gusts": 0.5},
    "Attract": {"target": "caster", "strength": 40}, "Vortex": {"target": "target", "strength": 30},
    "Turbulence": {"strength": 6}, "Orbit": {"target": "target", "speed": 0.5},
    "Homing": {"target": "target", "speed": 25}, "Bounce": {"floor": 18},
}
NEW_SHAPES: dict[str, dict] = {
    "Point": {}, "Ring": {"radius": 3}, "Circle": {"radius": 3}, "Rect": {"w": 6, "h": 2},
    "Cone": {"direction": 270, "width": 40}, "Line": {"x0": -4, "y0": 0, "x1": 4, "y1": 0},
}


def cue_kind(cue: dict) -> str:
    return next((k for k in CUE_KINDS if k in cue), "?")


def describe(cue: dict) -> str:
    """A cue in a few words, for the timeline."""
    k = cue_kind(cue)
    v = cue.get(k)
    after = f" +{cue['after']:g}s" if cue.get("after") else ""
    if k == "particles":
        extra = " (changed)" if cue.get("changes") else ""
        return f"✦ {v} at {cue.get('at', 'caster')}{extra}{after}"
    if k == "projectile":
        return f"➝ projectile {v.get('glyph', '●')} speed {v.get('speed', 30):g}{after}"
    if k == "beam":
        return f"═ beam{after}"
    if k in ("shake", "hitstop"):
        return f"{'≋' if k == 'shake' else '⏸'} {k} {v:g}{after}"
    if k in ("flash", "tint"):
        return f"◐ {k} {v.get('who', 'target')} {v.get('color', '')}{after}"
    if k == "sound":
        return f"♪ {v}{after}"
    return f"! event {v}{after}"


@dataclass
class Field:
    """One line of the inspector: a label, where its value lives in the cue (a path), and how
    it's changed."""
    label: str
    path: tuple
    kind: str                      # number, text, choice, bool, json, colors
    step: float = 0.05
    lo: float = 0.0
    hi: float = 100.0
    choices: Sequence[str] = ()


def fields_for(row: tuple) -> list[Field]:
    """The inspector's lines for a timeline row: ``("phase", i)`` or ``("cue", i, j)``."""
    if row[0] == "phase":
        return [Field("Name", ("name",), "text"), Field("Seconds", ("seconds",), "number", 0.05, 0, 10)]
    return []


def cue_fields(cue: dict) -> list[Field]:
    k = cue_kind(cue)
    out: list[Field] = []
    if k == "particles":
        out += [Field("Particles", ("particles",), "choice", choices=list(PRESETS)),
                Field("At", ("at",), "choice", choices=list(PLACES)),
                Field("Changes", ("changes",), "json"),
                Field("Keep after its phase", ("keep",), "bool")]
    elif k == "projectile":
        out += [Field("Glyph", ("projectile", "glyph"), "text"), Field("Colour", ("projectile", "color"), "text"),
                Field("Speed", ("projectile", "speed"), "number", 2, 1, 200),
                Field("Arc", ("projectile", "arc"), "number", 0.5, 0, 20)]
    elif k == "beam":
        out += [Field("Colours", ("beam", "colors"), "colors"), Field("Glyph (empty: by direction)",
                                                                        ("beam", "glyph"), "text")]
    elif k in ("shake", "hitstop"):
        out += [Field("Amount" if k == "shake" else "Seconds", (k,), "number", 0.05 if k == "shake" else 0.01, 0, 1)]
    elif k in ("flash", "tint"):
        out += [Field("On", (k, "who"), "choice", choices=["caster", "target", "screen"]),
                Field("Colour", (k, "color"), "text"), Field("Seconds", (k, "seconds"), "number", 0.05, 0, 10)]
    elif k == "sound":
        out += [Field("Sound", ("sound",), "choice", choices=list(SOUNDS) + list(TUNES)),
                Field("Volume", ("volume",), "number", 0.1, 0, 1)]
    else:
        out += [Field("Event", ("event",), "text")]
    out.append(Field("Starts after (s)", ("after",), "number", 0.05, 0, 10))
    return out


def get_path(d: dict, path: tuple, default: Any = None) -> Any:
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return default
        d = d[p]
    return d


def set_path(d: dict, path: tuple, value: Any) -> None:
    for p in path[:-1]:
        d = d.setdefault(p, {})
    if value is None or value == "" and path[-1] in ("glyph",):
        d.pop(path[-1], None)
    else:
        d[path[-1]] = value


class FXDoc:
    """An ability's look as data, with the edits the editor makes (each checked, each undoable)."""

    def __init__(self, fx: AbilityFX | None = None):
        self.data = (fx or blank()).to_data()
        self.undo_stack: list[dict] = []
        self.dirty = False

    @property
    def fx(self) -> AbilityFX:
        return AbilityFX.from_data(self.data)

    def rows(self) -> list[tuple]:
        out: list[tuple] = []
        for i, ph in enumerate(self.data["phases"]):
            out.append(("phase", i))
            out += [("cue", i, j) for j in range(len(ph["cues"]))]
        return out

    def change(self, fn: Callable[[dict], None]) -> None:
        """Make an edit: ``fn`` changes a copy, which must still be a valid ability."""
        new = copy.deepcopy(self.data)
        fn(new)
        try:
            AbilityFX.from_data(new)
        except CorruptSaveError as e:
            raise HearthValueError(str(e.message).replace("not an ability effect: ", "")) from e
        self.undo_stack.append(self.data)
        del self.undo_stack[:-200]
        self.data, self.dirty = new, True

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.data, self.dirty = self.undo_stack.pop(), True
        return True

    def item(self, row: tuple) -> dict:
        ph = self.data["phases"][row[1]]
        return ph if row[0] == "phase" else ph["cues"][row[2]]

    def add_phase(self, after: int, name: str = "phase") -> None:
        self.change(lambda d: d["phases"].insert(after + 1, {"name": name, "seconds": 0.3, "cues": []}))

    def add_cue(self, phase: int, cue: dict) -> None:
        self.change(lambda d: d["phases"][phase]["cues"].append(copy.deepcopy(cue)))

    def remove(self, row: tuple) -> None:
        if row[0] == "phase":
            if len(self.data["phases"]) == 1:
                raise HearthValueError("an ability keeps at least one phase")
            self.change(lambda d: d["phases"].pop(row[1]))
        else:
            self.change(lambda d: d["phases"][row[1]]["cues"].pop(row[2]))

    def move(self, row: tuple, by: int) -> tuple:
        """Move a phase or cue up or down (a cue can move into the next phase). Returns its new row."""
        if row[0] == "phase":
            i, j = row[1], row[1] + by
            if not 0 <= j < len(self.data["phases"]):
                return row

            def swap(d):
                d["phases"][i], d["phases"][j] = d["phases"][j], d["phases"][i]
            self.change(swap)
            return ("phase", j)
        i, j = row[1], row[2]
        cues = self.data["phases"][i]["cues"]
        if 0 <= j + by < len(cues):
            def swap_cue(d):
                c = d["phases"][i]["cues"]
                c[j], c[j + by] = c[j + by], c[j]
            self.change(swap_cue)
            return ("cue", i, j + by)
        k = i + by                                   # over the edge: into the next or last phase
        if not 0 <= k < len(self.data["phases"]):
            return row

        def hop(d):
            cue = d["phases"][i]["cues"].pop(j)
            target = d["phases"][k]["cues"]
            target.insert(0 if by > 0 else len(target), cue)
        self.change(hop)
        return ("cue", k, 0 if by > 0 else len(self.data["phases"][k]["cues"]) - 1)

    def set(self, row: tuple, path: tuple, value: Any) -> None:
        self.change(lambda d: set_path(d["phases"][row[1]] if row[0] == "phase"
                                       else d["phases"][row[1]]["cues"][row[2]], path, value))

    def save(self, path: Path) -> None:
        try:
            atomic_write(path, json.dumps(self.data, indent=2, ensure_ascii=False) + "\n")
        except OSError as e:
            raise StorageError(f"couldn't save {path.name}", cause=e, path=str(path)) from e
        self.dirty = False

    def python(self) -> str:
        return ("from hearthglyph.term.abilityfx import AbilityFX\n\nLOOK = AbilityFX.from_data("
                + json.dumps(self.data, indent=4, ensure_ascii=False).replace("true", "True")
                .replace("false", "False").replace("null", "None") + ")\n")


def blank() -> AbilityFX:
    """Where a new ability starts: a wind-up, an impact and what lingers."""
    return AbilityFX("new ability", [
        Phase("wind-up", 0.3, [{"particles": "magic_mote", "at": "caster"}, {"sound": "charge"}]),
        Phase("impact", 0.3, [{"particles": "spark", "at": "target"}, {"event": "hit"}, {"sound": "hit"},
                              {"shake": 0.3}]),
        Phase("linger", 0.6, [{"tint": {"who": "target", "color": "#ffcf5a", "seconds": 0.6}}])])


# --------------------------------------------------------------------------------- scene
class FXEditor(Scene):
    """Edit an ability's look, with a stage to watch it on."""
    animated = True
    mouse_moves = True                         # the toolbar's tooltips follow the mouse

    def __init__(self, path: "str | Path | None" = None, player: Player | None = None, seed: int = 1):
        self.path = Path(path) if path is not None else None
        self.doc = FXDoc()
        self.open_error: str | None = None
        if self.path is not None and self.path.exists():
            try:
                self.doc = FXDoc(AbilityFX.load(self.path))
            except HearthglyphException as e:
                self.open_error = e.describe()
        self.row_i = 0
        self.field_i = 0
        self.focus = "timeline"
        self.loop = False
        self.sounds = player if player is not None else Player(volume=0.6)
        self.particles = ParticleSystem(seed=seed)
        self.shake, self.flash, self.hitstop = Shake(max_x=2, max_y=1), Flash(), HitStop()
        self.cast: Cast | None = None
        self.stage = (50, 14)
        self.seed = seed
        self.chrome = Chrome(self.commands,
                             order=["File", "Ability", "Timeline", "Add a cue", "Behaviours", "Shape"],
                             hide=["Start from"],
                             tools=[("Open…", "⌂"), ("Save", "↓"), ("New", "+"), "|", ("Undo", "↶"), "|",
                                    ("Play", "▶"), ("Loop", "↻"), ("Sound on/off", "♪"), "|",
                                    ("Add a phase", "⊞"), ("Remove", "✕"), "|", ("Copy the Python", "⧉")],
                             context=lambda x, y: self.chrome.entries("Timeline", "Add a cue"))

    # ---------------------------------------------------------------- rows
    @property
    def rows(self) -> list[tuple]:
        return self.doc.rows()

    @property
    def row(self) -> tuple:
        rows = self.rows
        self.row_i = max(0, min(self.row_i, len(rows) - 1))
        return rows[self.row_i]

    def select(self, row: tuple) -> None:
        if row in self.rows:
            self.row_i = self.rows.index(row)

    @property
    def fields(self) -> list[Field]:
        row = self.row
        return fields_for(row) if row[0] == "phase" else cue_fields(self.doc.item(row))

    def spots(self) -> tuple[tuple[int, int], tuple[int, int]]:
        w, h = self.stage
        return (max(2, w // 6), h - 3), (w - max(3, w // 6), h - 3)

    # ---------------------------------------------------------------- edits
    def edit(self, fn: Callable[[], Any]) -> Any:
        """Run an edit, saying why if it's refused."""
        try:
            return fn()
        except HearthValueError as e:
            if self.app is not None:
                alert(self.app, "Can't do that", e.describe())
            return None

    def add_cue(self, kind: str) -> None:
        phase = self.row[1]
        self.edit(lambda: self.doc.add_cue(phase, NEW_CUES[kind]))
        self.select(("cue", phase, len(self.doc.data["phases"][phase]["cues"]) - 1))

    def add_phase(self) -> None:
        def go(name: str) -> None:
            after = self.row[1]
            if self.edit(lambda: self.doc.add_phase(after, name.strip() or "phase")) is None and \
                    self.doc.data["phases"][min(after + 1, len(self.doc.data["phases"]) - 1)]["name"] == name:
                self.select(("phase", after + 1))
        ask_text(self.app, "New phase", "Its name (wind-up, cast, travel, impact, linger...)", go, value="impact")

    def remove(self) -> None:
        self.edit(lambda: self.doc.remove(self.row))

    def move(self, by: int) -> None:
        new = self.edit(lambda: self.doc.move(self.row, by))
        if new:
            self.select(new)

    def change_field(self, by: int) -> None:
        f = self.fields[self.field_i]
        item = self.doc.item(self.row)
        cur = get_path(item, f.path)
        if f.kind == "number":
            v = round(min(f.hi, max(f.lo, (cur or 0) + f.step * by)), 4)
            self.edit(lambda: self.doc.set(self.row, f.path, v))
        elif f.kind == "choice":
            choices = list(f.choices)
            i = choices.index(cur) if cur in choices else 0
            self.edit(lambda: self.doc.set(self.row, f.path, choices[(i + by) % len(choices)]))
        elif f.kind == "bool":
            self.edit(lambda: self.doc.set(self.row, f.path, not cur or None))

    def type_field(self) -> None:
        f = self.fields[self.field_i]
        item = self.doc.item(self.row)
        cur = get_path(item, f.path)
        if f.kind in ("choice",):
            open_palette(self.app, [Command(c, (lambda c=c: self.edit(lambda: self.doc.set(self.row, f.path, c))),
                                            group=f.label, hint="now" if c == cur else "") for c in f.choices])
            return
        if f.kind == "bool":
            self.change_field(1)
            return
        if f.kind == "json":
            text = json.dumps(cur or {}, ensure_ascii=False)
            hint = "JSON: {\"colors\": [\"#fff\", ...], \"rate\": 40, \"add_behaviours\": [{\"Gravity\": {}}]}"
        elif f.kind == "colors":
            text = ", ".join(cur or [])
            hint = "#rrggbb, comma between"
        else:
            text = "" if cur is None else (f"{cur:g}" if isinstance(cur, float) else str(cur))
            hint = f.label

        def done(t: str) -> None:
            if f.kind == "json":
                try:
                    value = json.loads(t) if t.strip() else None
                except ValueError as e:
                    alert(self.app, "Not JSON", str(e))
                    return
            elif f.kind == "colors":
                value = [c.strip() for c in t.split(",") if c.strip()]
            elif f.kind == "number":
                try:
                    value = float(t)
                except ValueError:
                    alert(self.app, "Not a number", t)
                    return
            else:
                value = t
            self.edit(lambda: self.doc.set(self.row, f.path, value))
        ask_text(self.app, f.label, hint, done, value=text)

    def add_behaviour(self, name: str) -> None:
        row = self.row

        def go(d):
            cue = d["phases"][row[1]]["cues"][row[2]]
            cue.setdefault("changes", {}).setdefault("add_behaviours", []).append({name: dict(NEW_BEHAVIOURS[name])})
        self.edit(lambda: self.doc.change(go))

    def set_shape(self, name: str) -> None:
        self.edit(lambda: self.doc.set(self.row, ("changes", "shape"), {name: dict(NEW_SHAPES[name])}))

    def start_from(self, el: str, kind: str) -> None:
        def go() -> None:
            self.doc = FXDoc(ELEMENT_FX[el][kind].copy())
            self.doc.dirty = True
            self.row_i = 0
            self.play()
        self._unless_dirty(go)

    # ---------------------------------------------------------------- play
    def play(self) -> None:
        caster, target = self.spots()
        try:
            fx = self.doc.fx
        except HearthglyphException as e:
            alert(self.app, "Can't play it", e.describe())
            return
        self.particles.clear()
        self.cast = Cast(fx, caster, target, particles=self.particles, shake=self.shake, flash=self.flash,
                         hitstop=self.hitstop, sounds=self.sounds, seed=self.seed)

    # ---------------------------------------------------------------- files
    def save(self, then: Callable[[], Any] | None = None) -> None:
        if self.path is None:
            name = self.doc.data.get("name", "ability").replace(" ", "-") + ".json"
            pick_file(self.app, Path.cwd(), mode="save", name=name,
                      on_pick=lambda p: (setattr(self, "path", Path(p)), self.save(then)))
            return
        try:
            self.doc.save(self.path)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.app.toast(f"Saved {self.path.name}", "good", 2)
        if then:
            then()

    def open(self, path: Path) -> None:
        try:
            self.doc = FXDoc(AbilityFX.load(path))
            self.path, self.row_i = Path(path), 0
        except HearthglyphException as e:
            alert(self.app, "Couldn't open", e.describe())

    def _unless_dirty(self, action: Callable[[], Any]) -> None:
        if self.doc.dirty:
            confirm(self.app, "Unsaved changes", "Discard the changes to this ability?", action, yes="Discard",
                    no="Keep editing")
        else:
            action()

    def new(self) -> None:
        self._unless_dirty(lambda: (setattr(self, "doc", FXDoc()), setattr(self, "path", None),
                                    setattr(self, "row_i", 0)))

    def quit(self) -> None:
        def leave() -> None:
            self.sounds.stop()
            if self.app.stack[0] is self:
                self.app.quit()
            else:
                self.app.pop(self)
        self._unless_dirty(leave)

    def copy(self) -> None:
        self.app.copy(self.doc.python())
        self.app.toast("Copied the Python", "good", 2)

    def commands(self) -> list[Command]:
        row = self.row
        c = [Command("Play", self.play, key="space", group="Ability"),
             Command("Loop", lambda: setattr(self, "loop", not self.loop), key="l", group="Ability",
                     hint="on" if self.loop else "off", checked=self.loop),
             Command("Start from an element…", self.choose_start, group="Ability",
                     hint="fire, ice, lightning… as a bolt, beam, burst…"),
             Command("Name…", lambda: ask_text(self.app, "Name", "The ability's name",
                                               lambda t: self.edit(lambda: self.doc.change(
                                                   lambda d: d.__setitem__("name", t.strip() or "ability"))),
                                               value=self.doc.data.get("name", "")), group="Ability"),
             Command("Add a phase…", self.add_phase, key="n", group="Timeline"),
             Command("Remove", self.remove, key="x", group="Timeline"),
             Command("Undo", lambda: self.doc.undo(), key="ctrl+z", group="Timeline",
                     enabled=bool(self.doc.undo_stack))]
        c += [Command(f"Add {k}", (lambda k=k: self.add_cue(k)), group="Add a cue") for k in CUE_KINDS]
        if row[0] == "cue" and cue_kind(self.doc.item(row)) == "particles":
            c += [Command(f"Add {n}", (lambda n=n: self.add_behaviour(n)), group="Behaviours") for n in BEHAVIOURS]
            c += [Command(f"Shape: {n}", (lambda n=n: self.set_shape(n)), group="Shape") for n in NEW_SHAPES
                  if n in SHAPES]
        c += [Command(f"Start from {el} {k}", (lambda el=el, k=k: self.start_from(el, k)), group="Start from")
              for el in ELEMENT_FX for k in KINDS]
        c += [Command("Save", self.save, key="ctrl+s", group="File"),
              Command("Open…", lambda: self._unless_dirty(lambda: pick_file(
                  self.app, Path.cwd(), patterns=["*.json"], on_pick=self.open)), key="ctrl+o", group="File"),
              Command("New", self.new, key="ctrl+n", group="File"),
              Command("Copy the Python", self.copy, key="c", group="File"),
              Command("Sound on/off", self.toggle_sound, key="m", group="File", checked=self.sounds.enabled),
              Command("Quit", self.quit, key="q", group="File")]
        return c

    def choose_start(self) -> None:
        open_palette(self.app, [c for c in self.commands() if c.group == "Start from"])

    def toggle_sound(self) -> None:
        self.sounds.enabled = not self.sounds.enabled
        self.app.toast("Sound " + ("on" if self.sounds.enabled else "off"), "info", 2)

    # ---------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        common = {"space": self.play, "l": lambda: setattr(self, "loop", not self.loop),
                  "m": self.toggle_sound, "ctrl+z": lambda: self.doc.undo(), "ctrl+s": self.save,
                  "ctrl+o": lambda: self._unless_dirty(lambda: pick_file(self.app, Path.cwd(), patterns=["*.json"],
                                                                         on_pick=self.open)),
                  "ctrl+n": self.new, "ctrl+p": lambda: open_palette(self.app, self.commands), "c": self.copy,
                  "q": self.quit, "escape": self.quit if self.focus == "timeline" else
                  (lambda: setattr(self, "focus", "timeline"))}
        if k in common:
            common[k]()
            return True
        if k == "tab":
            self.focus = "inspector" if self.focus == "timeline" else "timeline"
            self.field_i = 0
            return True
        if self.focus == "timeline":
            if k in ("up", "k"):
                self.row_i = max(0, self.row_i - 1)
            elif k in ("down", "j"):
                self.row_i = min(len(self.rows) - 1, self.row_i + 1)
            elif k == "enter":
                self.focus, self.field_i = "inspector", 0
            elif k == "a":
                open_palette(self.app, [Command(f"{kind}", (lambda kind=kind: self.add_cue(kind)), group="Add a cue",
                                                hint=describe(NEW_CUES[kind])) for kind in CUE_KINDS])
            elif k == "n":
                self.add_phase()
            elif k in ("x", "delete", "backspace"):
                self.remove()
            elif k in ("[", "shift+up"):
                self.move(-1)
            elif k in ("]", "shift+down"):
                self.move(1)
            else:
                return False
            return True
        n = len(self.fields)
        if k in ("up", "k"):
            self.field_i = (self.field_i - 1) % n
        elif k in ("down", "j"):
            self.field_i = (self.field_i + 1) % n
        elif k in ("left", "right"):
            self.change_field(-1 if k == "left" else 1)
        elif k == "enter":
            self.type_field()
        else:
            return False
        return True

    def on_enter(self) -> None:
        self.play()

    def update(self, dt: float) -> None:
        self.chrome.update(dt)                                # animated: redrawn every frame anyway
        if self.open_error and self.app is not None:
            msg, self.open_error = self.open_error, None
            alert(self.app, "Couldn't open", msg)
        self.shake.update(dt)
        self.flash.update(dt)
        dt = self.hitstop.scale(dt)
        if self.cast is not None:
            self.cast.update(dt)
            if self.cast.done and self.loop:
                self.play()
        self.particles.update(dt)

    # ---------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        th = theme()
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        left_w = min(44, max(28, W * 2 // 5))
        dirty = " *" if self.doc.dirty else ""
        title = f"{self.doc.data.get('name', 'ability')}{dirty}"
        tl = panel(s, Rect(0, 0, left_w, H - 1), title, focus=self.focus == "timeline")
        playing = self.cast.phase_name if self.cast is not None and not self.cast.finished else None
        rows = self.rows
        top = max(0, min(self.row_i - tl.height // 2, len(rows) - tl.height))
        for y, row in enumerate(rows[top:top + tl.height]):
            on = top + y == self.row_i
            if row[0] == "phase":
                ph = self.doc.data["phases"][row[1]]
                now = "▶" if playing == ph["name"] else " "
                text = f"{now}{ph['name']}  {ph['seconds']:g}s"
                style = th.title
            else:
                text = "   " + describe(self.doc.item(row))
                style = th.text
            tl.text(0, y, truncate(text, tl.width), th.accent if on else style)
            if on:
                tl.text(tl.width - 1, y, "◀", th.accent)
        rw = W - left_w
        stage_h = max(6, (H - 1) * 3 // 5)
        st = panel(s, Rect(left_w, 0, rw, stage_h), "Stage · space plays" + (" · looping" if self.loop else ""),
                   focus=False)
        if (st.width, st.height) != self.stage:
            self.stage = (st.width, st.height)
        dx, dy = self.shake.offset()
        caster, target = self.spots()
        for who, glyph, base in ((caster, "@", "#ffd27a"), (target, "W", "#c070e0")):
            st.text(who[0] + dx, who[1] + dy, glyph, "bold " + self.flash.tint(who, base))
        if self.cast is not None:
            self.cast.draw(st, (-dx, -dy))
        self.particles.draw(st, origin=(-dx, -dy))
        ins = panel(s, Rect(left_w, stage_h, rw, H - 1 - stage_h),
                    "Phase" if self.row[0] == "phase" else cue_kind(self.doc.item(self.row)).capitalize(),
                    focus=self.focus == "inspector")
        item = self.doc.item(self.row)
        for i, f in enumerate(self.fields):
            if i >= ins.height:
                break
            on = self.focus == "inspector" and i == self.field_i
            v = get_path(item, f.path)
            if f.kind == "json":
                shown = json.dumps(v, ensure_ascii=False) if v else "(none)"
            elif f.kind == "colors":
                shown = ", ".join(v or [])
            elif f.kind == "bool":
                shown = "yes" if v else "no"
            elif isinstance(v, float):
                shown = f"{v:g}"
            else:
                shown = "" if v is None else str(v)
            ins.text(0, i, truncate(("▶ " if on else "  ") + f.label, 30), th.accent if on else th.muted)
            ins.text(31, i, truncate(shown, max(0, ins.width - 31)), th.text)
        hints = ([("↑↓", "choose"), ("a", "add cue"), ("n", "phase"), ("x", "remove"), ("[ ]", "move"),
                  ("tab", "inspect")] if self.focus == "timeline"
                 else [("↑↓", "choose"), ("←→", "change"), ("enter", "type/pick"), ("tab", "timeline")])
        key_hints(s, H - 1, hints + [("space", "play"), ("ctrl+s", "save"), ("f10", "menus"), ("ctrl+p", "all")], 1)
        self.chrome.draw_tips(full)


def run_fxeditor(path: "str | None" = None, **app_options: Any) -> None:
    from ..term import App
    App(FXEditor(path), **app_options).run()
