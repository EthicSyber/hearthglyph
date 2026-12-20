"""The monster editor: a roguelike's monsters, with how a fight with each tends to go.

    hearthglyph monsteredit [monsters.json]

The left list is the bestiary; the fields are a :class:`~hearthglyph.engine.rogue.Kind`'s. On
the right, toe-to-toe odds against a hero as they'd likely be on each floor (``fight_odds``),
so a change shows at once whether a monster is a pushover or a wall. ``g`` tries the monster
in a real fight: a run on its floor with it next to you.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..engine.rogue import KINDS, Kind, RogueScene, Run, fight_odds, save_monsters, typical_hero
from ..errors import CorruptSaveError
from ..term import Surface
from .dataedit import DataEditor, Field, read_json

FIELDS = (
    Field("key", "key", "text"), Field("name", "name", "text"), Field("glyph", "glyph", "text"),
    Field("colour", "color", "text"), Field("health", "hp", "int", 1, 1), Field("attack", "attack", "int", 1, 0),
    Field("defence", "defence", "int", 1, 0, default=0), Field("speed", "speed", "float", 0.25, 0.25, 4, default=1.0),
    Field("sight", "sight", "int", 1, 1, 20, default=8), Field("depths", "depths", "pair", default=[1, 99]),
    Field("how often", "weight", "float", 0.5, 0, default=1.0), Field("pack", "pack", "int", 1, 1, 8, default=1),
    Field("flees under", "brave", "float", 0.1, 0, 0.9, default=0.0), Field("xp", "xp", "int", 1, 0, default=1),
    Field("drops", "loot", "text", default=""), Field("boss", "boss", "bool", default=False),
)


class MonsterEditor(DataEditor):
    """The monster editor (see the module's notes)."""
    title = "Monsters"

    def __init__(self, path: Any = None, kinds: "tuple[Kind, ...] | None" = None, back: Any = None):
        if path is not None and Path(path).exists():
            data = read_json(path).get("monsters", [])
        else:
            data = [k.to_data() for k in (kinds or KINDS)]
        super().__init__({"monsters": data}, path)
        self.back = back
        self.odds: list[tuple[int, dict]] = []
        self.changed()

    def fields(self, list_name: str) -> list[Field]:
        return list(FIELDS)

    def kinds(self) -> list[Kind]:
        return [Kind.from_data(d) for d in self.items]

    def check(self) -> None:
        keys = [k.key for k in self.kinds()]
        if len(set(keys)) != len(keys):
            raise CorruptSaveError("two monsters share a key")

    def blank(self, list_name: str) -> dict:
        return Kind("newt", "newt", "n", "#c8c0b0", 5, 2).to_data()

    def label(self, list_name: str, item: dict) -> str:
        return f"{item.get('glyph', '?')} {item.get('name', item.get('key'))}"

    def save_to(self, path: Any) -> None:
        save_monsters(path, self.kinds())

    def changed(self) -> None:
        self.odds = []
        if not self.items:
            return
        k = Kind.from_data(self.item)
        lo = max(1, k.depths[0])
        floors = range(4, 8) if k.boss else range(lo, min(lo + 5, max(lo, k.depths[1])) + 1)
        self.odds = [(d, fight_odds(k, d, fights=60, seed=d)) for d in floors]

    def more_keys(self, k: str) -> bool:
        if k == "g" and self.item is not None and self.app is not None:
            self.app.push(self.trial())
            return True
        return False

    def trial(self) -> RogueScene:
        """A run on the monster's first floor with one of it beside you (``esc`` comes back)."""
        kind = Kind.from_data(self.item)
        floor = 6 if kind.boss else max(1, kind.depths[0])
        kinds = tuple(self.kinds())

        def make(seed: int) -> Run:
            run = Run(seed, kinds, depth=floor)
            hero = typical_hero(floor)
            for name in ("level", "base_attack", "base_defence", "hp", "max_hp"):
                setattr(run.hero, name, getattr(hero, name))
            while run.depth < floor:
                run.hero.at = run.floor.down
                run.act("down")
            f = run.floor
            f.actors.clear()
            x, y = run.hero.at
            spot = next(((x + dx, y + dy) for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2), (1, 0), (-1, 0), (0, 1),
                                                         (0, -1)) if f.walkable(x + dx, y + dy)), run.hero.at)
            run.spawn(f, kind, spot).awake = True
            run.look()
            run.say(f"{kind.name[:1].upper() + kind.name[1:]} on floor {floor}: fight it (q to go back).")
            return run
        return RogueScene(make, 1, f"Trying {kind.name}", back=lambda: self.app.pop(self.app.scene))

    def hints(self) -> list:
        return super().hints()[:-1] + [("g", "try it")]

    def draw_preview(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        if self.item is None:
            return
        k = Kind.from_data(self.item)
        s.text(x, y, k.glyph, f"bold {k.color}")
        s.text(x + 2, y, k.name[:width - 2], "bold #ffd27a")
        s.text(x, y + 2, "One on one with a hero as"[:width], "#a8a090")
        s.text(x, y + 3, "they'd be on each floor:"[:width], "#a8a090")
        s.text(x, y + 5, "floor  wins  blows  hurt"[:width], "#6a6258")
        for i, (d, o) in enumerate(self.odds):
            colour = "#6ad06a" if o["won"] > 0.95 and o["hurt"] < 0.2 else "#ffd27a" if o["won"] > 0.6 else "#ff6a5a"
            s.text(x, y + 6 + i, f"{d:>5}  {o['won'] * 100:3.0f}%  {o['blows']:5.1f}  {o['hurt'] * 100:3.0f}%"[:width],
                   colour)
        r = y + 7 + len(self.odds)
        for line in ([f"comes in packs of {k.pack}"] if k.pack > 1 else []) + \
                    ([f"runs when under {k.brave * 100:.0f}% health"] if k.brave else []) + \
                    ([f"acts {k.speed:g} times a turn"] if k.speed != 1 else []):
            s.text(x, r, line[:width], "#a8a090")
            r += 1


__all__ = ["FIELDS", "MonsterEditor"]
