"""The model editor: build things out of boxes, bricks, wedges, cylinders, roofs, arches and more,
seen from above, the front, the side and in 3D (:mod:`hearthglyph.engine.kit3d`).

    hearthglyph modeledit                  # something new
    hearthglyph modeledit cart.obj         # a file of yours
    hearthglyph modeledit cottage          # start from a sample: cottage, table or lantern

It works as the 3D level editor does: click to choose, drag to move, drag a corner to stretch, drag
anywhere else to draw a box; ? explains. 1 to 9 and 0 choose a shape and space puts it down. A
brick goes down whole at the cross, which moves on to where the next one goes.

r turns the chosen piece · m copies it to the other side, mirrored · d copies it · enter changes its
surface, colour and the rest · t faces it with a surface · c colours it · p walks round it, life
size · ctrl+s saves. The file is an ordinary model: hearthglyph models shows it, and a level can use
it as a prop.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Mapping

from ..engine.kit3d import CHOICES, KITS, PIECES, SHAPES, Kit3D, check_piece, load_kit, piece_mesh, value
from ..engine.level3d import SURFACES, Level3D, LevelWalk3D, skin
from ..engine.math3d import Vec3
from ..engine.world3d import World3D
from ..errors import HearthglyphException
from ..term import alert, ask_text, open_palette
from ..term.chrome import Chrome
from ..term.dialogs import Command
from ..term.mode7 import Texture
from ..term.pixels import PixelCanvas
from .worldedit import WorldEditor

TOOLS = ("box", "brick", "cylinder", "cone", "ball", "wedge", "roof", "arch", "ring", "light")
SHAPE_COLORS = {"box": "#a89a84", "brick": "#c06a48", "wedge": "#8ab070", "roof": "#d0603a", "pyramid": "#c0a050", "cylinder": "#5a9ae0",
                "cone": "#50b0c0", "ball": "#b080e0", "ring": "#e08ac0", "arch": "#c8b898", "rock": "#8a8478", "light": "#ffe080"}
TINTS = {"none": "", "white": "#e8e4dc", "grey": "#8a8a92", "charcoal": "#3a3e48", "wood": "#8a5e36", "dark wood": "#5a3e28",
         "brick red": "#a0523a", "red": "#c03a2a", "orange": "#e07a3a", "gold": "#e8b840", "green": "#5a8a3a", "dark green": "#2e5a38",
         "teal": "#3a8a8a", "blue": "#3a6ac0", "sky": "#8ab8e0", "purple": "#7a4aa0", "pink": "#e08ab0", "sand": "#d8c090"}
BRICK = (0.5, 0.25, 0.25)
HELP = """These are four views of one model, and the yellow cross is the same place in each. Click a view or press tab to use it. The arrows move the cross; , and . move it away from you and nearer.

Add: a number chooses a shape, space puts it down: twice, for its corners, or drag one. A brick takes one press.

Change: click a piece, then drag it, or a corner to stretch it. r turns it, m mirrors it, t surface, c colour.

enter settings · x remove · ctrl+z undo · p walk round it"""


class _Yard(Level3D):
    """A lawn with one thing on it, to walk round."""
    kit: Kit3D

    def build(self, tile: float = 4.0) -> World3D:
        w = super().build(tile)
        w.place(self.kit.prop())
        return w


class ModelEditor(WorldEditor):
    """Build a model out of pieces.

    :param level: a :class:`~hearthglyph.engine.kit3d.Kit3D`, one of
        :data:`~hearthglyph.engine.kit3d.KITS` by name, a file (which needn't be there yet), or None
        for a new one
    :param back: called to leave, when another editor opened this one
    """
    kinds, boxes, choices, surfaces = PIECES, SHAPES, CHOICES, SURFACES                     # type: ignore[assignment]
    tools, tall, colors = TOOLS, {}, SHAPE_COLORS                                           # type: ignore[assignment]
    steps = (0.01, 0.025, 0.05, 0.125, 0.25, 0.5, 1.0)                                      # type: ignore[assignment]
    title, help, above, least = "The model editor", HELP, 0.0, 0.02
    nearest = 0.004
    whole = "the model"
    keys = [("g", "move"), ("r", "turn"), ("m", "mirror"), ("t", "surface"), ("c", "colour"), ("enter", "settings"), ("p", "walk"), ("ctrl+s", "save")]
    made, samples, extension = Kit3D, KITS, ".obj"                                          # type: ignore[assignment]
    load = staticmethod(load_kit)                                                           # type: ignore[assignment]
    value = staticmethod(value)

    def __init__(self, level: Any = None, mode: str | None = None, back: Callable[[], Any] | None = None):
        self.back = back
        super().__init__(level, mode)
        level = self.level
        self.kind, self.step = "box", 0.25
        lo, hi = level.bounds
        far = lo.distance(hi)
        self.close = max(0.01, min(1.0, max((hi.x - lo.x) / 36, (hi.y - lo.y) / 22, (hi.z - lo.z) / 22, 0.05 if not level.items else 0)))
        self.far = max(1.5, far * 1.3)
        if level.items:
            self.step = next((s for s in self.steps if s >= far / 40), 0.25)
        self.middle = lo.lerp(hi, 0.5)
        self.chrome = Chrome(self.commands, order=["File", "Edit", "Put down", "View"], hide=["Surfaces", "Colours"],
                             tools=[("Save", "↓"), ("Undo", "↶"), "|", ("Walk round it", "▶"), ("Everything…", "+"), "|",
                                    ("Turn it", "↻"), ("Mirror it", "⇋"), ("Surface…", "▦"), ("Colour…", "●")])

    @staticmethod
    def blank(name: str = "model") -> Any:
        """Something to start on: nothing yet."""
        return Kit3D(name)

    # ---------------------------------------------------------------- what's different from a level
    def home(self) -> Vec3:
        return Vec3(0, 0, 0)

    def move_home(self, by: Vec3) -> None:
        """Nothing chosen: move the whole of it."""
        def change(kit: Any) -> None:
            for i in kit.items:
                for k in ("low", "high", "at"):
                    if k in i:
                        i[k] = list(Vec3(*i[k]) + by)
        self.edit(change)

    def props(self) -> tuple[str, ...]:
        return ()

    def put(self) -> None:
        """Put down a corner, a light, or a whole brick (and go on to where the next one goes)."""
        if self.kind != "brick":
            super().put()
            return
        size = Vec3(*self.brush.get("brick", BRICK))
        says = {"low": list(self.at), "high": list(self.at + size), **{k: self.brush[k] for k in ("surface", "color") if k in self.brush}}
        self._add(says)
        self.at = Vec3(*(round(v, 4) for v in self.at + (size.x, 0, 0)))
        self.follow()

    def _add(self, says: Mapping[str, Any]) -> None:
        more = {k: self.brush[k] for k in ("surface", "color") if k in self.brush and k in self.kinds[self.kind]}
        super()._add({**more, **says})
        if self.kind == "brick" and self.item is not None:
            self.brush["brick"] = tuple(Vec3(*self.item["high"]) - self.item["low"])

    def turn(self, by: float = 15, way: str = "turn") -> None:
        """Turn the chosen piece about its middle."""
        if self.item is None or way not in self.kinds[self.item["kind"]]:
            self.say("choose a piece first (click it, or j and k)")
            return
        self.set(way, (self.value(self.item, way) + by) % 360)

    def mirror(self) -> None:
        """Another of the chosen piece on the other side of the middle line, mirrored."""
        if self.item is None:
            self.say("choose a piece first (click it, or j and k)")
            return
        new = dict(self.item)
        if "low" in new:
            (x0, y0, z0), (x1, y1, z1) = new["low"], new["high"]
            new["low"], new["high"] = [-x1, y0, z0], [-x0, y1, z1]
            for k in ("turn", "roll"):
                new[k] = -self.value(new, k) % 360
        else:
            new["at"] = [-new["at"][0], *new["at"][1:]]
        if check_piece(new) == check_piece(self.item):
            self.say("it's in the middle already")
        elif self.edit(lambda kit: kit.items.append(new)):
            self.chosen = len(self.level.items) - 1

    def paint(self, color: str) -> None:
        """Colour the chosen piece, and new ones from now on."""
        self.brush["color"] = color
        if self.item is not None and "color" in self.kinds[self.item["kind"]]:
            self.set("color", color)

    def surface_list(self) -> None:
        """Choose a surface from a list."""
        open_palette(self.app, [Command(s.replace("_", " "), lambda s=s: self.face(s)) for s in self.choices["surface"]])

    def color_list(self) -> None:
        """Choose a colour from a list, or type one."""
        def typed() -> None:
            ask_text(self.app, "Colour", "Like #c03a2a", lambda t: self.paint(t.strip()), value=str(self.brush.get("color", "")))
        open_palette(self.app, [Command("Type one…", typed), *(Command(f"{n}  {c}", lambda c=c: self.paint(c)) for n, c in TINTS.items())])

    # ---------------------------------------------------------------- settings
    def fields(self) -> list[str]:
        if self.item is None:
            return ["name", "solid"]
        return super().fields()

    def get(self, name: str) -> Any:
        return getattr(self.level, name) if self.item is None else super().get(name)

    def set(self, name: str, new: Any) -> bool:
        if name == "color" and isinstance(new, str) and new in TINTS:
            new = TINTS[new]
        return super().set(name, new)

    def options(self, name: str) -> tuple[Any, ...] | None:
        if self.item is None:
            return (False, True) if name == "solid" else None
        return super().options(name)

    def nudge(self, by: int, big: bool = False) -> None:
        name = self.fields()[min(self.row, len(self.fields()) - 1)]
        amount = {"sides": 1, "seed": 1, "taper": 0.1, "rough": 0.1, "grain": 0.1, "lean": 15, "roll": 15, "thick": 0.05, "reach": 1}.get(name)
        if amount is not None and self.item is not None:
            self.set(name, type(amount)(round(self.get(name) + by * amount * (3 if big else 1), 4)))
        else:
            super().nudge(by, big)

    def type_in(self) -> None:
        if self.item is not None and self.fields()[min(self.row, len(self.fields()) - 1)] == "color":
            self.color_list()
        else:
            super().type_in()

    # ---------------------------------------------------------------- files and looking
    def save(self) -> None:
        if not any("low" in i for i in self.level.items):
            self.say("there's nothing in it yet")
            return
        super().save()

    def leave(self) -> None:
        """Back to whatever opened this, or out."""
        if self.back is not None:
            self.back()
        else:
            self.app.quit()

    def play(self, here: bool = False) -> None:
        """Walk round it, life size (esc comes back)."""
        lo, hi = self.level.bounds
        far = max(12.0, *(abs(v) + 8 for v in (lo.x, hi.x, lo.z, hi.z)))
        try:
            yard = _Yard(self.level.name, items=[{"kind": "block", "low": [-far, -1, -far], "high": [far, 0, far], "surface": "grass"}],
                         start=(0, 0, max(hi.z, 0) + max(2.5, (hi.y - lo.y) * 1.2), 0))
            yard.kit = self.level                                                           # type: ignore[assignment]
            scene = LevelWalk3D(yard, back=lambda: self.app.pop(scene), mode=self.mode)
            you = scene.you
            drop = math.atan2((lo.y + hi.y) / 2 - you.eyes.y, max(0.5, you.at.z - (lo.z + hi.z) / 2))
            you.look(math.degrees(drop))                         # at it, however low or tall
        except HearthglyphException as e:
            alert(self.app, "There's nothing to walk round yet", e.describe())
            return
        self.app.push(scene)

    # ---------------------------------------------------------------- the menus
    def commands(self) -> list[Command]:
        drop = {"Play", "Play from the cross", "Roofs off in 3D", "Quit", "Change this model…", "A model of yours…", "The item before", "The item after"}
        out = [c for c in super().commands() if c.label not in drop and not c.label.startswith(("Put down: ", "Surface: "))]
        some = self.chosen is not None
        out += [Command("Quit" if self.back is None else "Back", lambda: self.unless_lost(self.leave), key="q", group="File"),
                Command("Turn it", self.turn, key="r", group="Edit", enabled=some),
                Command("Lean it", lambda: self.turn(way="lean"), key="R", group="Edit", enabled=some),
                Command("Mirror it", self.mirror, key="m", group="Edit", enabled=some),
                Command("Surface…", self.surface_list, key="t", group="Edit"),
                Command("Colour…", self.color_list, key="c", group="Edit"),
                Command("The piece before", lambda: self.cycle(-1), key="j", group="Edit"),
                Command("The piece after", lambda: self.cycle(1), key="k", group="Edit"),
                Command("Walk round it", self.play, key="f5", group="View"),
                Command("Leave out what's above, in 3D", self.roofs, key="h", group="View", checked=self.cut)]
        out += [Command(f"Surface: {s.replace('_', ' ')}", lambda s=s: self.face(s), group="Surfaces") for s in self.choices["surface"]]
        return out

    def label(self) -> str:
        s, c = (self.brush.get(k) if k in self.kinds[self.kind] else None for k in ("surface", "color"))
        said = " ".join(t for t in (s.replace("_", " ") if s and s != "plain" else "", c or "") if t)
        return self.kind + (f" ({said})" if said else "")

    # ---------------------------------------------------------------- drawing
    def outline(self, c: PixelCanvas, item: Mapping[str, Any], box: tuple[int, int, int, int], spot: Callable[[Any], tuple[int, int]],
                color: str, chosen: bool) -> None:
        """A piece in a flat view: its own outline, and the box it fills while it's chosen."""
        ring = _around([spot(p) for p in piece_mesh(item).vertices])
        for p, q in zip(ring, ring[1:] + ring[:1]):
            c.line(*p, *q, color)
        if item["kind"] == "arch" and not any(self.value(item, k) for k in ("turn", "lean", "roll")) and spot((0, 0, 0)) == spot((0, 0, 1)):
            t = self.value(item, "thick")                              # from the front, its opening too
            (x0, y0, _), (x1, y1, _) = item["low"], item["high"]
            c.rect(*_box(spot((x0 + t, y0, 0)), spot((x1 - t, y1 - t, 0))), color)
        if chosen:
            super().outline(c, item, box, spot, "#8a7a30", chosen)
            for p, q in zip(ring, ring[1:] + ring[:1]):
                c.line(*p, *q, color)

    def draw_home(self, c: PixelCanvas, name: str, spot: Callable[[Any], tuple[int, int]]) -> None:
        """The way it faces: towards you in the front view."""
        if name != "front":
            (x, y), (x1, y1) = spot((0, 0, 0)), spot((0, 0, 1))
            k = 7 / max(1, abs(x1 - x) + abs(y1 - y))
            c.line(x, y, round(x + (x1 - x) * k), round(y + (y1 - y) * k), "#50e0ff")
        c.circle(*spot((0, 0, 0)), 1, "#50e0ff", fill=True)

    def skin_of(self, item: Mapping[str, Any]) -> Any:
        s, c = self.value(item, "surface"), self.value(item, "color")
        return Texture(["a"], {"a": c or "#b0a898"}) if s == "plain" else skin(s, c)

    def notes(self) -> list[str]:
        kit = self.level
        if not any("low" in i for i in kit.items):
            return ["Draw a box with the mouse,", "or press space for each", "corner. ? explains."] if not kit.items else ["! only a light in it so far"]
        lo, hi = kit.bounds
        size = hi - lo
        try:
            faces = kit.model().triangles                                                    # type: ignore[attr-defined]
        except HearthglyphException as e:
            return [f"! {e}"]
        out = [f"! {self.trouble}"] if self.trouble else []
        out += [f"{len(kit.items)} pieces, {faces} triangles", f"{size.x:.3g} wide, {size.y:.3g} high,", f"{size.z:.3g} deep (you're 1.8 high)"]
        if faces > 1500:
            out.append("! a lot to draw: fewer sides?")
        return out


def _box(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int, int, int]:
    return min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]) + 1, abs(a[1] - b[1]) + 1


def _around(points: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The points a string pulled tight round them all would touch."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def half(run: list[tuple[int, int]]) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for p in run:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


__all__ = ["ModelEditor", "TOOLS", "TINTS"]
