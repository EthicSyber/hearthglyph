"""The armoury editor: the weapons and enemies of your 3D levels, with the sums of a fight and an
arena to try them in.

    hearthglyph armouryedit [armoury.json]

Everything that comes with hearthglyph is listed to change or copy; the file holds only what you've
changed or added, and any level in the same folder uses it. ``tab`` goes between weapons and enemies.
On the right, the chosen one's model, and how many attacks it takes to beat each enemy (or how many
each weapon needs). ``g`` fights it in the arena: a weapon against ``v``'s choice of enemy, an enemy
against you with every weapon, ``+`` and ``-`` of them. ``x`` on one of hearthglyph's puts it back as
it came. ``e`` opens a model of yours in the model editor.
"""
from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from ..engine.armoury3d import STOCK, Armoury3D, hits, lasts, per_second, takes, to_record
from ..engine.kit3d import KITS
from ..engine.level3d import ARMOURY, SUPPLIES, Level3D
from ..engine.model3d import SAMPLES, Actor3D
from ..engine.render3d import Camera3D, Renderer3D
from ..engine.shoot3d import DAMAGE, FOES, WEAPONS, FoeKind3D, Shooter3D, Weapon3D, model_of
from ..errors import CorruptSaveError, HearthglyphException
from ..term import Surface, alert
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.sound import SOUNDS
from .dataedit import DataEditor, Field

WALK = 5.0                                                        # how fast you walk (LevelWalk3D.steer)
WEAPON_FIELDS = (
    Field("name", "name", "text"), Field("way", "way", "choice", choices=("swing", "shot", "bolt"), default="shot"),
    Field("model", "model", "choice", default="crossbow"), Field("damage", "damage", "float", 1, 0, default=25.0),
    Field("reach", "reach", "float", 0.5, 0.5, default=60.0), Field("every (s)", "every", "float", 0.05, 0.05, default=0.6),
    Field("uses", "ammo", "choice", choices=("", *(s for s in SUPPLIES if s != "health")), default=""), Field("how many", "uses", "int", 1, 0, default=1),
    Field("clip", "clip", "int", 1, 0, default=0), Field("reload (s)", "reload", "float", 0.1, 0, default=1.2),
    Field("at once", "shots", "int", 1, 1, 20, default=1), Field("spread", "spread", "float", 1, 0, 90, default=0.0),
    Field("bolt speed", "speed", "float", 1, 1, default=18.0), Field("bursts", "splash", "float", 0.2, 0, default=0.0),
    Field("push", "push", "float", 0.5, 0, default=2.0), Field("colour", "color", "text", default="#e8d8a0"),
    Field("sound", "sound", "choice", choices=tuple(SOUNDS), default="whoosh"),
    Field("hits with", "hits", "choice", choices=("", *DAMAGE), default=""),
    Field("held right", "held 0", "float", 0.01, 0, 2), Field("held up", "held 1", "float", 0.01, -2, 2),
    Field("held ahead", "held 2", "float", 0.01, 0, 2), Field("held size", "held 3", "float", 0.05, 0.05, 5))
FOE_FIELDS = (
    Field("name", "name", "text"), Field("model", "model", "choice", default="skeleton"), Field("health", "hp", "float", 5, 1, default=50.0),
    Field("speed", "speed", "float", 0.1, 0, 12, default=2.6), Field("damage", "damage", "float", 1, 0, default=10.0),
    Field("reach", "reach", "float", 0.1, 0, default=1.7), Field("every (s)", "every", "float", 0.05, 0.05, default=1.4),
    Field("wind-up (s)", "windup", "float", 0.05, 0, default=0.42), Field("throws", "throws", "choice", default=""),
    Field("keeps off", "keep", "float", 0.5, 0, default=0.0), Field("sees", "sight", "float", 1, 0, default=18.0),
    Field("hovers at", "fly", "float", 0.1, 0, 5, default=0.0), Field("tall", "height", "float", 0.1, 0.2, 6, default=1.7),
    Field("half as wide", "radius", "float", 0.05, 0.1, 2, default=0.35), Field("model size", "scale", "float", 0.05, 0.1, 6, default=1.0),
    Field("flinches", "flinch", "float", 0.05, 0, 1, default=0.6), Field("sound", "sound", "choice", choices=tuple(SOUNDS), default="bump"),
    *(Field(f"takes {k}", f"takes {k}", "float", 0.05, 0, 5, default=1.0) for k in DAMAGE),
    Field("summons", "summons", "choice", default=""), Field("summons at", "summon_at", "text", default=""))
STOCK_ROWS = {"weapons": {n: to_record(w) for n, w in STOCK.items()}, "enemies": {n: to_record(k) for n, k in FOES.items()}}


class ArmouryEditor(DataEditor):
    """The editor (see the module's notes).

    :param path: the file, which needn't be there yet; levels only look for ``armoury.json``
    :param back: called to leave, when another editor opened this one
    """
    title = "Weapons and enemies"
    animated = True

    def __init__(self, path: Any = None, back: Callable[[], Any] | None = None, mode: str | None = None):
        path = Path(ARMOURY if path is None else path)
        own = Armoury3D.load(path) if path.exists() else Armoury3D(folder=path.parent)
        lists = {}
        for name, mine in (("weapons", own.weapons), ("enemies", own.foes)):
            lists[name] = list({**{n: dict(r) for n, r in STOCK_ROWS[name].items()}, **{n: to_record(t) for n, t in mine.items()}}.values())
        self.arm = own
        self.back, self.mode = back, mode or pixel_mode()
        self.many = 2
        self.against = "skeleton"
        self.t, self._looked = 0.0, -2.0
        self._here: list[str] = []                                # the model files beside it
        self.trouble = ""
        self.actor: Actor3D | None = None
        self._sized: tuple[Any, Any] = (None, None)               # the model shown, and the corners of its box
        self.light = Renderer3D((-0.6, 1.2, 0.8), 0.4)
        super().__init__(lists, path)
        self.changed()

    # ---------------------------------------------------------------- the data
    def fields(self, list_name: str) -> list[Field]:
        if self.t >= self._looked + 2:                            # asked for every frame
            folder = self.arm.folder
            self._here = sorted(p.relative_to(folder).as_posix() for d in ("*.obj", "models/*.obj") for p in folder.glob(d))
            self._looked = self.t
        here = self._here
        out = []
        for f in WEAPON_FIELDS if list_name == "weapons" else FOE_FIELDS:
            if f.key == "model":
                stock = ("sword", "crossbow", "staff", "") if list_name == "weapons" else ()
                f = replace(f, choices=(*here, *stock, *(m for m in (*SAMPLES, *KITS) if m not in stock)))
            elif f.key == "summons":
                f = replace(f, choices=("", *(e["name"] for e in self.lists["enemies"])))
            elif f.key == "throws":
                f = replace(f, choices=("", *(w["name"] for w in self.lists["weapons"] if w.get("way", "shot") == "bolt")))
            out.append(f)
        return out

    def armoury(self) -> Armoury3D:
        """What's been changed or added, as an :class:`~hearthglyph.engine.armoury3d.Armoury3D`."""
        rows = {n: [r for r in self.lists[n] if r != STOCK_ROWS[n].get(r["name"])] for n in self.lists}
        return Armoury3D.from_data({"format": 1, "weapons": rows["weapons"], "foes": rows["enemies"]}, self.path.parent)

    def check(self) -> None:
        for n, rows in self.lists.items():
            names = [r["name"] for r in rows]
            twice = next((x for x in names if names.count(x) > 1), None)
            if twice:
                raise CorruptSaveError(f"there's a {twice} already")
            gone = next((x for x in STOCK_ROWS[n] if x not in names), None)
            if gone:
                raise CorruptSaveError(f"the {gone} comes with hearthglyph: copy it with n, and name the copy")
        self.armoury()

    def value(self, f: Field) -> Any:
        if f.key == "summon_at":
            return " ".join(f"{s:.0%}" for s in self.item.get("summon_at", ()))
        if f.key.startswith("takes "):
            return dict(self.item.get("takes", {})).get(f.key[6:], 1.0)
        if f.key.startswith("held "):
            return self.item.get("held", Weapon3D("x").held)[int(f.key[5:])]
        return super().value(f)

    def set_value(self, f: Field, value: Any) -> bool:
        if f.key == "summon_at":
            try:
                shares = sorted({round(float(w.rstrip("%")) / (100 if "%" in w or float(w.rstrip("%")) > 1 else 1), 3)
                                 for w in str(value or "").replace(",", " ").split()}, reverse=True)
            except ValueError:
                self.note("as shares of its health, such as 66% 33%")
                return False
            if not shares:
                return self.change(lambda: (self.item.pop("summon_at", None), self.item.pop("summons", None)))
            return self.change(lambda: self.item.__setitem__("summon_at", shares))
        if f.key == "summons":                                    # what it summons, and when: both or neither
            if not value:
                return self.change(lambda: (self.item.pop("summon_at", None), self.item.pop("summons", None)))
            return self.change(lambda: (self.item.__setitem__("summons", value), self.item.setdefault("summon_at", [0.5])))
        if f.key.startswith("takes "):
            takes = dict(self.item.get("takes", {}))
            if value is None or value == 1.0:
                takes.pop(f.key[6:], None)
            else:
                takes[f.key[6:]] = value

            def do() -> None:
                if takes:
                    self.item["takes"] = takes
                else:
                    self.item.pop("takes", None)
            return self.change(do)
        if f.key.startswith("held "):
            held = list(self.item.get("held", Weapon3D("x").held))
            held[int(f.key[5:])] = value if value is not None else Weapon3D("x").held[int(f.key[5:])]
            return super().set_value(Field(f.label, "held", "stats"), held)
        if f.key == "name":
            old, new = self.item["name"], str(value or "").strip()

            def do() -> None:
                self.item["name"] = new
                for r in self.lists["enemies"] if self.names[self.which] == "weapons" else ():
                    if r.get("throws") == old:
                        r["throws"] = new
            return self.change(do)
        if value == f.default or value == "" and f.key == "throws":
            return self.change(lambda: self.item.pop(f.key, None))
        return self.change(lambda: self.item.__setitem__(f.key, value))       # "" is a choice: nothing in the hand

    def label(self, list_name: str, item: dict) -> str:
        stock = STOCK_ROWS[list_name].get(item["name"])
        return f"{item['name']}{'' if item == stock else ' ~' if stock else ' +'}"

    def save_to(self, path: Any) -> None:
        self.armoury().save(path)

    def changed(self) -> None:
        self.arm = self.armoury()
        self.actor, self.trouble = None, ""
        if self.item is None:
            return
        try:
            thing = self.thing
            if thing.model:
                model = model_of(thing.model)
                if self._sized[0] is not model:                    # it takes a while: every clip is tried
                    self._sized = model, model.reach()
                self.actor = Actor3D(model)
                self.actor.play(next((c for c in ("walk", "idle") if c in self.actor.model.clips), None))
        except HearthglyphException as e:
            self.trouble = str(e)

    @property
    def thing(self) -> Weapon3D | FoeKind3D:
        """The chosen weapon or enemy, ready to use."""
        there: dict[str, Any] = self.arm.arms if self.names[self.which] == "weapons" else self.arm.kinds
        return there[self.item["name"]]

    # ---------------------------------------------------------------- keys
    def list_key(self, k: str) -> bool:
        if k == "x" and self.item is not None:
            stock = STOCK_ROWS[self.names[self.which]].get(self.item["name"])
            if stock is not None:
                if self.item == stock:
                    self.note("that comes with hearthglyph, and is as it came")
                else:
                    self.change(lambda: self.items.__setitem__(self.row, dict(stock)))
                return True
        if k in ("[", "]"):                                       # the order means nothing here
            return False
        return super().list_key(k)

    def more_keys(self, k: str) -> bool:
        if k == "g" and self.item is not None:
            try:
                self.app.push(self.arena())
            except HearthglyphException as e:
                alert(self.app, "It can't fight yet", e.describe())
        elif k in ("+", "=", "-"):
            self.many = max(1, min(6, self.many + (-1 if k == "-" else 1)))
        elif k == "v":
            names = list(self.arm.kinds)
            self.against = names[(names.index(self.against) + 1) % len(names) if self.against in names else 0]
        elif k == "e":
            self.edit_model()
        else:
            return False
        return True

    def edit_model(self) -> None:
        """Open the chosen one's model in the model editor, if it's a file."""
        name = self.item.get("model", "") if self.item else ""
        if not name.endswith(".obj"):
            self.note("only a model of your own, a .obj file beside this one, can be changed")
            return
        from .modeledit import ModelEditor
        try:
            scene = ModelEditor(self.arm.folder / name, mode=self.mode, back=lambda: (self.app.pop(scene), self.changed()))
        except HearthglyphException as e:
            alert(self.app, "Couldn't open it", e.describe())
            return
        self.app.push(scene)

    def leave(self) -> None:
        if self.dirty:
            from ..term import confirm
            confirm(self.app, "Not saved", "Lose the changes you haven't saved?", self._leave)
        else:
            self._leave()

    def _leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            super().leave()

    def arena(self) -> "Arena3D":
        """A fight with the chosen one (esc comes back)."""
        from ..games.options import sounds
        thing = self.thing
        if isinstance(thing, Weapon3D):
            if not thing.model and thing.name in STOCK:
                raise CorruptSaveError(f"only enemies use the {thing.name}: try one that throws it")
            foe, weapons = self.against if self.against in self.arm.kinds else "skeleton", (thing.name,)
        else:
            foe, weapons = thing.name, tuple(n for n, w in self.arm.arms.items() if w.model)
        return Arena3D(self.arm, foe, self.many, weapons, back=lambda: self.app.pop(self.app.scene), sounds=sounds(), mode=self.mode)

    def hints(self) -> list:
        if self.pane == "list":
            return [("↑↓", "choose"), ("→", "change it"), ("tab", "weapons, enemies"), ("g", "fight"), ("+-", "how many"), ("n", "copy"),
                    ("x", "remove"), ("^s", "save"), ("^z", "undo"), ("q", "quit")]
        return [("↑↓", "field"), ("←→", "change"), ("enter", "type"), ("g", "fight"), ("esc", "back"), ("^s", "save"), ("^z", "undo")]

    # ---------------------------------------------------------------- drawing
    def update(self, dt: float) -> None:
        self.t += dt
        if self.actor is not None:
            self.actor.update(dt)

    def draw_preview(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        rows = self.sums(width)
        tall = height - len(rows) - 1
        if tall >= 6:
            self.picture(s, x, y, width, min(tall, 18))
            y += min(tall, 18) + 1
        for text, style in rows:
            s.text(x, y, text[:width], style)
            y += 1

    def picture(self, s: Surface, x: int, y: int, width: int, tall: int) -> None:
        """The model, going round."""
        if self.actor is None:
            s.text(x, y + tall // 2, (self.trouble or "nothing to see")[:width], "#ff8a70" if self.trouble else "#6a6258")
            return
        c = PixelCanvas.for_cells(width, tall, self.mode, fill="#12101a")
        lo, hi = self._sized[1]
        mid, size = lo.lerp(hi, 0.5), hi - lo
        wide, high = math.hypot(size.x, size.z) / 2, size.y / 2
        cam = Camera3D(fov=50)
        k = math.tan(math.radians(25))
        off = max(wide / k, high * 1.1 / (k * c.height * c.aspect / c.width)) + wide * 0.4
        cam.orbit(mid, max(0.3, off), self.t * 40 % 360, 12)
        self.light.draw(c, cam, self.actor.objects())
        c.draw(s, x, y)

    def sums(self, width: int) -> list[tuple[str, str]]:
        """What a fight comes to, in lines."""
        dim, head, lit = "#a8a090", "#6a6258", "#f0e0c0"
        thing = self.thing
        out: list[tuple[str, str]] = []

        def table(rows: list[tuple[str, float, float]]) -> None:
            for name, n, seconds in rows:
                color = "#6ad06a" if seconds < 2 else "#ffd27a" if seconds < 5 else "#ff8a5a"
                out.append((f"{name:<14.14}{_count(n):>4}  {_seconds(seconds):>7}", color))
        if isinstance(thing, Weapon3D):
            each = f"{thing.damage:g}" + (f" × {thing.shots}" if thing.shots > 1 else "")
            out += [(f"{each} an attack, {per_second(thing):.0f} a second", lit), ("", dim), ("to beat       hits     time", head)]
            table([(n, hits(thing, k), takes(thing, k)) for n, k in self.arm.kinds.items()])
            out += [("", dim), (f"g: fight {self.many} × {self.against} (v, + -)", dim)]
        else:
            n, seconds = lasts(thing)
            out.append((f"You last {_count(n)} hits, {_seconds(seconds)}", lit))
            if thing.throws is not None:
                n, seconds = lasts(thing, throwing=True)
                out.append((f"or {_count(n)} × {thing.throws.name}, {_seconds(seconds)}", lit))
            gap = WALK - thing.speed
            out.append((f"You're {abs(gap):.1f} m/s {'faster' if gap > 0 else 'slower'}" if abs(gap) > 0.05 else "As fast as you are", dim))
            out += [("", dim), ("beaten by     hits     time", head)]
            table([(n, hits(w, thing), takes(w, thing)) for n, w in self.arm.arms.items() if w.model])
            out += [("", dim), (f"g: fight {self.many} of them (+ -)", dim)]
        return out


def _count(n: float) -> str:
    return "–" if n == math.inf else f"{n:.0f}"


def _seconds(n: float) -> str:
    return "never" if n == math.inf else "at once" if n < 0.05 else f"{n:.1f} s"


class Arena3D(Shooter3D):
    """A hall to try a fight in: enter starts it again, whoever won.

    :param armoury: the weapons and enemies there are
    :param foe: who to fight, and ``many`` how many of them
    :param weapons: what you have; there's plenty for them to use
    """

    def __init__(self, armoury: Armoury3D, foe: str, many: int = 1, weapons: tuple[str, ...] = tuple(WEAPONS), **more: Any):
        lv = Level3D("The arena", sky="none", start=(0, 0.4, 10, 0), light=0.5, intro=f"{many} × {foe}. Enter starts again, esc goes back.")
        lv.add("room", low=[-13, 0, -13], high=[13, 6, 13], surface="stonework")
        for x in (-6, 6):
            for z in (-5, 5):
                lv.add("block", low=[x - 0.6, 0.4, z - 0.6], high=[x + 0.6, 5.6, z + 0.6], surface="brickwork")
                lv.add("lamp", at=[x * 1.6, 3.5, z], reach=11)
        lv.add("block", low=[-2.5, 0.4, -1], high=[2.5, 1.3, 0], surface="stonework")
        lv.armoury = armoury
        for i in range(many):
            lv.add("foe", at=[(i - (many - 1) / 2) * 2.2, 0.4, -9], foe=foe, turn=0)
        super().__init__(lv, weapons=weapons, ammo=dict.fromkeys((s for s in SUPPLIES if s != "health"), 200), **more)

    def handle(self, ev: Any) -> bool:
        if str(ev) == "enter":
            self.restart()
            return True
        return super().handle(ev)

    def event(self, event: str, what: Any) -> None:
        super().event(event, what)
        if event == "dead" and self.battle.left == 0:
            self.say(f"Beaten in {self.time:.1f} s, with {self.battle.health:.0f} health left. Enter goes again.")


__all__ = ["ArmouryEditor", "Arena3D", "WEAPON_FIELDS", "FOE_FIELDS"]
