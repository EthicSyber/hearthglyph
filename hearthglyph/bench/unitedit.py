"""The unit editor: a strategy game's units, buildings, weapons and armours, and its tech tree.

    hearthglyph unitedit [rules.json]

Six lists (``tab`` goes from one to the next):

- **units**: everything that moves, with its numbers, its weapon and armour, what it needs and
  its words (title, role, what it is);
- **buildings**: what doesn't move: size, power, what it needs and what it makes, a refinery
  and what comes free with it, and a turret's gun;
- **weapons**: what each does to every armour, and what it is;
- **armours**: what each is (a new one starts at full damage from every weapon);
- **ground**: each kind of ground on a map: its key, whether it can be walked, how slow, built on
  or seen past, whether it burns, whether it's a liquid, what it yields, and how it looks;
- **resources**: what harvesters dig: how much in a tile, the store it fills (money, or its own)
  and what each is worth there. A unit's ``also costs`` takes from those stores
  (``crystal 100``).

On the right: for a unit, who beats whom: how long it takes one of it to beat one of each
other kind, and the other way round; for a building, where it sits in the tech tree; for a
weapon or armour, its shares; for ground, how it looks and what it does. ``g`` tries the
chosen unit in the strategy lab: four of it against four of another kind (``v`` chooses which). A change that would break the rules (a
name something else uses, a weapon with no share for an armour) is refused with a note.
ctrl+s saves the whole rules file (:func:`~hearthglyph.engine.rts.save_rules`).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable

from ..engine.rts import (ABOUT, KINDS, LIQUIDS, MONEY, MOVES, RESOURCES, ROLES, TERRAINS, VERSUS, Field as Battlefield,
                          Resource, Terrain, UnitKind, _KIND_DEFAULTS, about_from_data, resources_from_data,
                          rules_from_data, save_rules, terrain_from_data)
from ..errors import CorruptSaveError, HearthValueError
from ..term import Surface
from .dataedit import DataEditor, Field, read_json

WORDS = (Field("name", "name", "text"), Field("title", "title", "text", default=""),
         Field("glyph", "glyph", "text"), Field("role", "role", "choice", choices=("",) + ROLES, default=""),
         Field("about", "about", "text", default=""))
FIGHT = (Field("health", "hp", "int", 10, 1, default=60), Field("reach", "reach", "float", 0.5, 0.5, 20, default=1.5),
         Field("damage", "damage", "int", 1, 0, default=8), Field("every", "every", "float", 0.1, 0.1, 10, default=1.0),
         Field("sight", "sight", "float", 1, 0, 30, default=7.0))
SHOT = (Field("shot speed", "shot_speed", "float", 1, 0, 60, default=0.0),
        Field("splash", "splash", "float", 0.25, 0, 5, default=0.0))
COST = (Field("cost", "cost", "int", 50, 0, default=0), Field("also costs", "costs", "stats", default={}),
        Field("build time", "time", "float", 1, 1, 120, default=5.0), Field("needs", "needs", "tags", default=[]))
UNIT_ONLY = (Field("speed", "speed", "float", 0.25, 0.25, 12, default=3.0),
             Field("carries", "carry", "int", 10, 0, default=0), Field("gathers", "gather", "float", 1, 0, default=0.0),
             Field("digs", "digs", "tags", default=[]),
             Field("moves", "moves", "choice", choices=MOVES, default="land"),
             Field("heals a second", "heal", "float", 1, 0, 100, default=0.0),
             Field("hacks for", "hacks", "float", 5, 0, 600, default=0.0),
             Field("seats", "holds", "int", 1, 0, 30, default=0))
BUILDING_ONLY = (Field("size", "size", "pair", default=[1, 1]), Field("power", "power", "int", 5, default=0),
                 Field("makes", "builds", "tags", default=[]), Field("refinery", "refinery", "bool", default=False),
                 Field("takes", "digs", "tags", default=[]), Field("comes with", "gives", "text", default=""),
                 Field("by water", "shore", "bool", default=False),
                 Field("charges", "charge", "float", 10, 0, 3600, default=0.0),
                 Field("blast", "blast", "float", 0.5, 0, 20, default=0.0))
ARENA = 4                       # of each side in a trial
GROUND = (Field("key", "key", "text"), Field("name", "name", "text"), Field("about", "about", "text", default=""),
          Field("walk", "walk", "bool", default=True), Field("slowness", "slow", "float", 0.1, 0.25, 10, default=1.0),
          Field("build on", "build", "bool", default=True), Field("blocks sight", "sight", "bool", default=False),
          Field("burns", "harm", "float", 1, 0, 200, default=0.0),
          Field("liquid", "liquid", "choice", choices=LIQUIDS, default=""),
          Field("looks", "text", "text", default="  "), Field("colour", "colour", "text", default="#888888"),
          Field("ground colour", "under", "text", default="#222222"))
GROUND_KEYS = "!$&()+/0123456789<>?@ABCDEFGHIJKLMNOPQRSUVWXYZ`abcdefghijklmnopqrstuvwxyz{}"


def _ground_item(t: Terrain) -> dict:
    data = t.to_data()
    text, colour, under = data.pop("look")
    return {**data, "text": text, "colour": colour, "under": under}


class UnitEditor(DataEditor):
    """The unit editor (see the module's notes).

    :param path: a rules file to open (and save to); without one, hearthglyph's own rules
    :param back: called to leave, when another scene opened this one
    """
    title = "Units"

    def __init__(self, path: Any = None, back: Callable[[], Any] | None = None):
        if path is not None and Path(path).exists():
            data = read_json(path)
            kinds, versus = rules_from_data(data)
            about, terrain, resources = about_from_data(data), terrain_from_data(data), resources_from_data(data)
        else:
            kinds, versus, about = dict(KINDS), {w: dict(r) for w, r in VERSUS.items()}, dict(ABOUT)
            terrain, resources = dict(TERRAINS), dict(RESOURCES)
        armours = list(dict.fromkeys(a for row in versus.values() for a in row))
        lists = {
            "units": [k.to_data() for k in kinds.values() if not k.building],
            "buildings": [k.to_data() for k in kinds.values() if k.building],
            "weapons": [{"name": w, "about": about.get(w, ""), **{f"vs {a}": row[a] for a in armours}}
                        for w, row in versus.items()],
            "armours": [{"name": a, "about": about.get(a, "")} for a in armours],
            "ground": [_ground_item(t) for t in terrain.values()],
            "resources": [r.to_data() for r in resources.values()],
        }
        for b in lists["buildings"]:
            b.setdefault("speed", 0)
        super().__init__(lists, path)
        self.back = back
        self.against = 0                                   # which other unit the trial fights

    # ------------------------------------------------------------- the rules
    def armours(self) -> list[str]:
        return [a["name"] for a in self.lists["armours"]]

    def weapons(self) -> list[str]:
        return [w["name"] for w in self.lists["weapons"]]

    def rules(self) -> tuple[dict[str, UnitKind], dict[str, dict[str, float]], dict[str, str]]:
        """``(kinds, versus, about)`` as the lists stand (raises if they don't make sense)."""
        versus = {w["name"]: {a: float(w.get(f"vs {a}", 1.0)) for a in self.armours()} for w in self.lists["weapons"]}
        about = {i["name"]: i.get("about", "") for i in (*self.lists["weapons"], *self.lists["armours"])
                 if i.get("about")}
        names = [i["name"] for i in (*self.lists["weapons"], *self.lists["armours"])]
        if len(set(names)) != len(names):
            raise CorruptSaveError("a weapon and an armour (or two of either) share a name")
        kinds, versus = rules_from_data({"versus": versus, "kinds": self.lists["units"] + self.lists["buildings"]})
        for k in kinds.values():
            if k.building != (k.name in {b["name"] for b in self.lists["buildings"]}):
                raise CorruptSaveError(f"the {k.name} needs a speed of 0 to be a building, and more to be a unit")
        return kinds, versus, about

    def terrain(self) -> dict[str, Terrain]:
        """The kinds of ground as the list stands (raises if they don't make sense)."""
        items = self.lists["ground"]
        ground = [Terrain(str(g.get("key", "")), str(g.get("name", "")), g.get("walk", True), g.get("slow", 1.0),
                          g.get("build", True), g.get("sight", False), g.get("harm", 0.0), g.get("liquid", ""),
                          (str(g.get("text", "  ")).ljust(2)[:2], str(g.get("colour", "#888888")),
                           str(g.get("under", "#222222"))), g.get("about", ""), g.get("yields", "")) for g in items]
        keys = [t.key for t in ground]
        if len(set(keys)) != len(keys):
            raise CorruptSaveError("two kinds of ground share a key")
        if not any(not t.walk for t in ground):
            raise CorruptSaveError("one kind of ground at least must be impassable, for a map's edge")
        return {t.key: t for t in ground}

    def resources(self) -> dict[str, Resource]:
        """The resources as the list stands (raises if they don't make sense)."""
        found = [Resource(str(r.get("name", "")), str(r.get("into", "")), r.get("worth", 1), r.get("amount", 500),
                          str(r.get("glyph", "◆")), str(r.get("colour", "#ffd27a")), str(r.get("about", "")))
                 for r in self.lists["resources"]]
        if len({r.name for r in found}) != len(found):
            raise CorruptSaveError("two resources share a name")
        return {r.name: r for r in found}

    def stores(self) -> list[str]:
        """Every store a cost can be paid from, besides money."""
        return sorted({r.get("into") or r["name"] for r in self.lists["resources"]} - {MONEY})

    def check(self) -> None:
        kinds = self.rules()[0]
        self.terrain()
        resources = self.resources()
        stores = set(self.stores())
        for k in kinds.values():
            odd = [n for n, _ in k.costs if n not in stores]
            if odd:
                raise CorruptSaveError(f"the {k.name} costs {', '.join(odd)}, which no resource fills")
            odd = [n for n in k.digs if n not in resources]
            if odd:
                raise CorruptSaveError(f"the {k.name} digs {', '.join(odd)}, which isn't a resource")

    def fields(self, list_name: str) -> list[Field]:
        weapon = Field("weapon", "weapon", "choice", choices=tuple(self.weapons()), default="blade")
        armour = Field("armour", "armour", "choice", choices=tuple(self.armours()), default="none")
        if list_name == "units":
            return [*WORDS, *FIGHT, weapon, armour, *SHOT, *UNIT_ONLY, *COST]
        if list_name == "buildings":
            return [*WORDS, Field("health", "hp", "int", 50, 1, default=60), armour, *COST, *BUILDING_ONLY,
                    Field("gun damage", "damage", "int", 1, 0, default=8), weapon,
                    *FIGHT[1:2], *FIGHT[3:], *SHOT]
        if list_name == "weapons":
            return [Field("name", "name", "text"), Field("about", "about", "text", default="")] + \
                [Field(f"vs {a}", f"vs {a}", "float", 0.05, 0, 5, default=1.0) for a in self.armours()]
        if list_name == "ground":
            return [*GROUND, Field("yields", "yields", "choice", default="",
                                   choices=("",) + tuple(r["name"] for r in self.lists["resources"]))]
        if list_name == "resources":
            return [Field("name", "name", "text"), Field("about", "about", "text", default=""),
                    Field("into", "into", "choice", default="",
                          choices=("", MONEY) + tuple(r["name"] for r in self.lists["resources"])),
                    Field("worth", "worth", "int", 1, 1, 100, default=1),
                    Field("in a tile", "amount", "int", 50, 1, 100000, default=500),
                    Field("glyph", "glyph", "text", default="◆"), Field("colour", "colour", "text", default="#ffd27a")]
        return [Field("name", "name", "text"), Field("about", "about", "text", default="")]

    def blank(self, list_name: str) -> dict:
        if list_name == "units":
            return {"name": "recruit", "glyph": "u"}
        if list_name == "buildings":
            return {"name": "hut", "glyph": "H", "speed": 0, "damage": 0}
        if list_name == "weapons":
            return {"name": "club", **{f"vs {a}": 1.0 for a in self.armours()}}
        if list_name == "resources":
            return {"name": f"resource-{len(self.lists['resources']) + 1}"}
        if list_name == "ground":
            return {"key": self._free_key(), "name": "new ground", "text": "  ", "colour": "#888888", "under": "#3a3a3a"}
        return {"name": "hide"}

    def _free_key(self) -> str:
        taken = {g.get("key") for g in self.lists["ground"]}
        return next(c for c in GROUND_KEYS if c not in taken)

    def label(self, list_name: str, item: dict) -> str:
        if list_name in ("units", "buildings"):
            return f"{item.get('glyph', '?')} {item.get('name')}"
        if list_name == "ground":
            return f"{item.get('key')} {item.get('name')}"
        if list_name == "resources":
            return f"{item.get('glyph', '◆')} {item.get('name')}"
        return str(item.get("name"))

    def value(self, f: Field) -> Any:
        if self.names[self.which] in ("ground", "resources"):
            return super().value(f)
        if f.key == "costs":
            return dict(self.item.get("costs", {}))
        if f.key in _KIND_DEFAULTS and f.key not in self.item:
            default = _KIND_DEFAULTS[f.key]
            return list(default) if isinstance(default, tuple) else default
        return super().value(f)

    def save_to(self, path: Any) -> None:
        kinds, versus, about = self.rules()
        save_rules(path, kinds, versus, about, self.terrain(), self.resources())

    # ---------------------------------------------------------------- changes
    def set_value(self, f: Field, value: Any) -> bool:
        old = self.item.get("name") if f.key == "name" else None
        which = self.names[self.which]
        if f.key == "name" and old and value and old != value and which in ("weapons", "armours"):
            def rename():                                  # follow the name through the rest
                self.item["name"] = value
                if which == "armours":
                    for w in self.lists["weapons"]:
                        if f"vs {old}" in w:
                            w[f"vs {value}"] = w.pop(f"vs {old}")
                key = "weapon" if which == "weapons" else "armour"
                for k in (*self.lists["units"], *self.lists["buildings"]):
                    if k.get(key) == old:
                        k[key] = value
            return self.change(rename)
        if f.key == "name" and old and value and old != value:
            def rename_kind():
                self.item["name"] = value
                for k in (*self.lists["units"], *self.lists["buildings"]):
                    for key in ("needs", "builds"):
                        if old in k.get(key, []):
                            k[key] = [value if n == old else n for n in k[key]]
                    if k.get("gives") == old:
                        k["gives"] = value
            return self.change(rename_kind)
        return super().set_value(f, value)

    def list_key(self, k: str) -> bool:
        which = self.names[self.which]
        if k == "n" and which == "ground":
            fresh = dict(self.item) if self.item else self.blank("ground")
            fresh.update(key=self._free_key(), name=f"{fresh.get('name', 'ground')} (copy)")
            if self.change(lambda: self.items.insert(self.row + 1, fresh)):
                self.row += 1
            return True
        if k == "n" and which == "armours":                # a new armour: every weapon hits it fully
            name = f"armour-{len(self.items) + 1}"

            def add():
                self.items.insert(self.row + 1, {"name": name})
                for w in self.lists["weapons"]:
                    w[f"vs {name}"] = 1.0
            if self.change(add):
                self.row += 1
            return True
        if k == "x" and which == "armours" and self.item is not None:
            gone = self.item["name"]

            def drop():
                self.items.pop(self.row)
                for w in self.lists["weapons"]:
                    w.pop(f"vs {gone}", None)
            if self.change(drop):
                self.row = min(self.row, max(0, len(self.items) - 1))
            return True
        return super().list_key(k)

    def more_keys(self, k: str) -> bool:
        if self.names[self.which] != "units" or self.item is None:
            return False
        if k == "v":
            others = self.others()
            if others:
                self.against = (self.against + 1) % len(others)
                self.note(f"Trials: against {others[self.against]}s.")
            return True
        if k == "g" and self.app is not None:
            try:
                self.app.push(self.trial())
            except (CorruptSaveError, HearthValueError, ValueError) as e:
                self.note(e.describe() if isinstance(e, HearthValueError) else str(e))
            return True
        return False

    def others(self) -> list[str]:
        me = self.item.get("name") if self.item else None
        return [u["name"] for u in self.lists["units"] if u["name"] != me and u.get("damage", 8) > 0]

    # ------------------------------------------------------------------ trial
    def trial(self):
        """The strategy lab: :data:`ARENA` of the chosen unit (yours) against as many of another
        kind, set to fight in the middle (esc or q comes back)."""
        from .rts_ui import RtsScene
        kinds, versus, _ = self.rules()
        terrain = self.terrain()
        mine = self.item["name"]
        others = self.others()
        theirs = others[self.against % len(others)] if others else mine
        sailing = any(kinds[n].moves == "water" for n in (mine, theirs))
        floor = next((k for k, t in terrain.items() if t.walk and t.liquid == "water"), None) if sailing else None
        if sailing and floor is None:
            raise ValueError("ships need ground that's both water and walkable (shallows) for a trial")
        floor = floor or next((k for k, t in terrain.items() if t.walk and not t.harm), ".")
        rows = ["#" * 34] + ["#" + floor * 32 + "#" for _ in range(12)] + ["#" * 34]

        def make() -> Battlefield:
            f = Battlefield(rows, kinds=kinds, versus=versus, fog=False, terrain=terrain)
            ours = [f.add(mine, 1, 4, 3 + 2 * i) for i in range(ARENA)]
            foes = [f.add(theirs, 2, 29, 3 + 2 * i) for i in range(ARENA)]
            f.command(ours, "attack_move", at=(25.5, 6.5))
            f.command(foes, "attack_move", at=(8.5, 6.5))
            return f
        return RtsScene(make=make, level=0, back=lambda: self.app.pop(self.app.scene),
                        title=f"{ARENA} {mine}s against {ARENA} {theirs}s")

    # ------------------------------------------------------------------- show
    def duel(self, a: UnitKind, b: UnitKind, versus: dict) -> float:
        """Seconds for one ``a`` to beat one ``b`` standing still (inf if it can't)."""
        share = versus.get(a.weapon, {}).get(b.armour, 1.0)
        per = max(1, round(a.damage * share)) if share > 0 and a.damage > 0 else 0
        if per == 0:
            return math.inf
        return (math.ceil(b.hp / per) - 1) * a.every

    def draw_preview(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        try:
            kinds, versus, about = self.rules()
        except (CorruptSaveError, ValueError):
            return
        which, item = self.names[self.which], self.item
        if item is None:
            return
        line = y

        def say(text: str, style: str = "#a8a090") -> None:
            nonlocal line
            if line < y + height:
                s.text(x, line, text[:width], style)
            line += 1
        if which in ("units", "buildings"):
            k = kinds.get(item["name"])
            if k is None:
                return
            say(f"{k.glyph} {k.label}" + (f" · {k.role}" if k.role else ""), "bold #ffd27a")
            for chunk in _wrap(k.about, width):
                say(chunk)
            line += 1
        if which == "units":
            k = kinds[item["name"]]
            say("one on one, standing still:", "#6a6258")
            say(f"{'against':<10} {'wins in':>8} {'dies in':>8}", "#6a6258")
            for other in kinds.values():
                if other.building or other.name == k.name:
                    continue
                win, lose = self.duel(k, other, versus), self.duel(other, k, versus)
                colour = "#6ad06a" if win < lose else "#ff6a5a" if win > lose else "#ffd27a"
                say(f"{other.name[:10]:<10} {_secs(win):>8} {_secs(lose):>8}", colour)
            line += 1
            others = self.others()
            if others:
                say(f"g: a trial against {others[self.against % len(others)]}s (v: another)", "#6a6258")
        elif which == "buildings":
            k = kinds[item["name"]]
            made_by = [b.name for b in kinds.values() if k.name in b.builds]
            say(f"made by: {', '.join(made_by) or 'nothing (placed at the start)'}")
            say(f"needs: {', '.join(k.needs) or 'nothing'}")
            say(f"makes: {', '.join(k.builds) or 'nothing'}")
            unlocks = [o.name for o in kinds.values() if k.name in o.needs]
            say(f"lets you make: {', '.join(unlocks) or 'nothing more'}")
            say(f"power: {'+' if k.power > 0 else ''}{k.power}" if k.power else "power: none")
            if k.gives:
                say(f"comes with a {k.gives}")
            if k.charge:
                say(f"a superweapon: {k.damage} ({k.weapon}) within {k.blast:g} tiles, every {k.charge:g} s",
                    "#ff8a4a")
            elif k.damage:
                say(f"shoots for {k.damage} ({k.weapon}) at {k.reach:g} tiles")
        elif which == "weapons":
            say(item["name"], "bold #ffd27a")
            for chunk in _wrap(item.get("about", ""), width):
                say(chunk)
            line += 1
            for a in self.armours():
                share = versus[item["name"]][a]
                bar = "█" * min(20, round(share * 10))
                say(f"{a[:10]:<10} {share:4.2f} {bar}", "#6ad06a" if share >= 1 else "#ffd27a" if share >= 0.5 else "#ff6a5a")
            users = [k.name for k in kinds.values() if k.weapon == item["name"] and k.damage]
            line += 1
            say(f"used by: {', '.join(users) or 'nothing yet'}")
        elif which == "ground":
            try:
                t = self.terrain()[item["key"]]
            except (CorruptSaveError, HearthValueError, KeyError):
                return
            say(f"{t.key} {t.name}", "bold #ffd27a")
            for chunk in _wrap(t.about, width):
                say(chunk)
            line += 1
            for _ in range(3):
                if line < y + height:
                    s.text(x, line, t.look[0] * 6, f"{t.look[1]} on {t.look[2]}")
                line += 1
            line += 1
            say("walk: " + ("no" if not t.walk else "yes" if t.slow == 1 else f"{t.slow:g} times as long"))
            say(f"build: {'yes' if t.build else 'no'} · sight: {'blocked' if t.sight else 'clear'}")
            if t.harm:
                say(f"burns {t.harm:g} a second", "#ff8a4a")
            if t.liquid:
                say(f"liquid: {t.liquid}" + (" (ships will sail it)" if t.liquid == "water" else ""))
            if t.yields:
                say(f"harvesters dig {t.yields} from it", "#e8c050")
        elif which == "resources":
            try:
                r = self.resources()[item["name"]]
            except (CorruptSaveError, HearthValueError, KeyError):
                return
            say(f"{r.glyph} {r.name}", f"bold {r.colour}")
            for chunk in _wrap(r.about, width):
                say(chunk)
            line += 1
            say(f"{r.amount} in each tile of its ground")
            say(f"brought in as {r.worth} {r.store} each" if r.worth != 1 else f"brought in as {r.store}")
            ground = [t.name for t in self.terrain().values() if t.yields == r.name]
            say(f"found in: {', '.join(ground) or 'no ground yet'}", "#a8a090" if ground else "#ff8a6a")
            wanting = [k.name for k in kinds.values() if r.store in dict(k.costs)]
            if r.store != MONEY:
                say(f"needed by: {', '.join(wanting) or 'nothing yet'}")
        else:
            say(item["name"], "bold #ffd27a")
            for chunk in _wrap(item.get("about", ""), width):
                say(chunk)
            line += 1
            for w in self.weapons():
                share = versus[w][item["name"]]
                say(f"{w[:10]:<10} {share:4.2f}", "#ff6a5a" if share >= 1 else "#ffd27a" if share >= 0.5 else "#6ad06a")
            worn = [k.name for k in kinds.values() if k.armour == item["name"]]
            line += 1
            say(f"worn by: {', '.join(worn) or 'nothing yet'}")

    def hints(self) -> list:
        extra = [("g", "try it"), ("v", "against")] if self.names[self.which] == "units" else []
        return super().hints()[:-1] + extra + [("q", "quit")]

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            super().leave()


def _secs(t: float) -> str:
    return "never" if math.isinf(t) else f"{t:.1f} s"


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in (text or "").split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(line)
    return out


__all__ = ["ARENA", "UnitEditor"]
