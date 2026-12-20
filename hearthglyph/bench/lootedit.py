"""The loot editor: a roguelike's things, affixes and rarities, with drops rolled as you edit.

    hearthglyph lootedit [loot.json]

``tab`` switches between the bases (the kinds of thing), the affixes and the rarities; the
fields are those of :class:`~hearthglyph.engine.loot.Base`, :class:`~hearthglyph.engine.loot.Affix`
and :class:`~hearthglyph.engine.loot.Rarity`. On the right: the chosen base made at every
rarity, or what the chosen affix lands on, and a handful of drops from one of the loot tables
(``t`` chooses which, ``[`` ``]`` the level, space rolls again). The tables themselves are kept
as they are in the file.
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any

from ..engine.loot import (PREFIX, SUFFIX, Forge, LootTable, sample_forge, sample_tables, tables_from_data,
                           tables_to_data)
from ..engine.rogue import save_loot
from ..errors import CorruptSaveError
from ..term import Surface
from .dataedit import DataEditor, Field, read_json

FIELDS = {
    "bases": (Field("key", "key", "text"), Field("name", "name", "text"), Field("kind", "kind", "text"),
              Field("stats", "stats", "stats", default={}), Field("tags", "tags", "tags", default=[]),
              Field("level", "level", "int", 1, 1, default=1), Field("price", "price", "int", 5, 0, default=0),
              Field("glyph", "glyph", "text", default="?"), Field("pile of", "stack", "int", 1, 1, default=1)),
    "affixes": (Field("key", "key", "text"), Field("name", "name", "text"),
                Field("goes", "kind", "choice", choices=(PREFIX, SUFFIX)),
                Field("stats", "stats", "stats", default={}), Field("fits", "tags", "tags", default=[]),
                Field("how often", "weight", "float", 0.1, 0, default=1.0),
                Field("from level", "level", "int", 1, 1, default=1), Field("group", "group", "text", default="")),
    "rarities": (Field("name", "name", "text"), Field("how often", "weight", "float", 1, 0),
                 Field("colour", "color", "text", default="#c8c0b0"), Field("affixes", "affixes", "pair", default=[0, 0]),
                 Field("power", "power", "float", 0.05, 0.1, default=1.0),
                 Field("price", "price", "float", 0.5, 0, default=1.0),
                 Field("from level", "level", "int", 1, 1, default=1)),
}


class LootEditor(DataEditor):
    """The loot editor (see the module's notes)."""
    title = "Loot"

    def __init__(self, path: Any = None, forge: Forge | None = None, tables: dict[str, LootTable] | None = None,
                 back: Any = None):
        if path is not None and Path(path).exists():
            data = read_json(path)
        else:
            data = (forge or sample_forge()).to_data()
            data["tables"] = tables_to_data(tables if tables is not None else sample_tables())
        self.table_data = data.get("tables", {})
        super().__init__({"bases": data["bases"], "affixes": data.get("affixes", []),
                          "rarities": data.get("rarities", [])}, path)
        self.back = back
        self.level, self.table, self.seed = 3, 0, 1
        self.forge: Forge | None = None
        self.tables: dict[str, LootTable] = {}
        self.changed()

    def fields(self, list_name: str) -> list[Field]:
        return list(FIELDS[list_name])

    def build(self) -> tuple[Forge, dict[str, LootTable]]:
        forge = Forge.from_data({"bases": self.lists["bases"], "affixes": self.lists["affixes"],
                                 "rarities": self.lists["rarities"]})
        return forge, tables_from_data(self.table_data)

    def check(self) -> None:
        for name in self.names:
            keys = [i.get("key", i.get("name")) for i in self.lists[name]]
            if len(set(keys)) != len(keys):
                raise CorruptSaveError(f"two {name} share a {'name' if name == 'rarities' else 'key'}")
        if not self.lists["rarities"]:
            raise CorruptSaveError("there must be at least one rarity")
        forge, tables = self.build()
        for t in tables.values():                         # every table still rolls
            t.roll(forge, 1, 20)

    def blank(self, list_name: str) -> dict:
        return {"bases": {"key": "thing", "name": "Thing", "kind": "trinket"},
                "affixes": {"key": "new", "name": "of Newness", "kind": SUFFIX, "stats": {"luck": [1, 2]}},
                "rarities": {"name": "new", "weight": 1}}[list_name]

    def label(self, list_name: str, item: dict) -> str:
        if list_name == "bases":
            return f"{item.get('glyph', '?')} {item.get('name')}"
        return str(item.get("name"))

    def save_to(self, path: Any) -> None:
        forge, tables = self.build()
        save_loot(path, forge, tables)

    def changed(self) -> None:
        try:
            self.forge, self.tables = self.build()
        except CorruptSaveError:
            self.forge, self.tables = None, {}

    def more_keys(self, k: str) -> bool:
        if k == "t" and self.tables:
            self.table = (self.table + 1) % len(self.tables)
        elif k in ("[", "]") and self.pane == "fields":
            self.level = max(1, min(20, self.level + (1 if k == "]" else -1)))
        elif k == "space":
            self.seed += 1
        else:
            return False
        return True

    def hints(self) -> list:
        return super().hints()[:-1] + [("t", "table"), ("space", "roll")]

    def draw_preview(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        forge = self.forge
        if forge is None or self.item is None:
            return
        name = self.names[self.which]
        r = y
        if name == "bases":
            key = self.item["key"]
            s.text(x, r, "Made at each rarity", "bold #ffd27a")
            for i, rar in enumerate(forge.rarities):
                thing = forge.make(key, random.Random(self.seed * 10 + i), level=max(self.level, rar.level),
                                   rarity=rar)
                stats = " ".join(f"{k} {v:+d}" for k, v in thing.stats.items())
                s.text(x, r + 1 + i, f"{thing.name}  {stats}"[:width], rar.color)
            r += 2 + len(forge.rarities)
        elif name == "affixes":
            a = forge.affixes.get(self.item["key"])
            fits = [b.name for b in forge.bases.values() if a is not None and b.fits(a) and b.stack == 1]
            s.text(x, r, "Fits", "bold #ffd27a")
            text = ", ".join(fits) or "nothing yet"
            for i in range(0, min(len(text), width * 3), width):
                r += 1
                s.text(x, r, text[i:i + width], "#c8c0b0")
            r += 2
        else:
            ch = forge.chances(self.level)
            s.text(x, r, f"Chances at level {self.level}", "bold #ffd27a")
            for i, rar in enumerate(forge.rarities):
                p = ch.get(rar.name, 0)
                s.text(x, r + 1 + i, f"{rar.name:<10} {p * 100:5.1f}%"[:width], rar.color if p else "#4a4440")
            r += 2 + len(forge.rarities)
        if self.tables:
            tname = list(self.tables)[self.table % len(self.tables)]
            drops = self.tables[tname].roll(forge, self.seed, self.level)
            s.text(x, r, f"The {tname} table, level {self.level}"[:width], "bold #ffd27a")
            r += 1
            if drops.gold:
                s.text(x, r, f"$ {drops.gold} gold", "#ffd27a")
                r += 1
            for thing in drops.things[:max(0, y + height - r)]:
                s.text(x, r, f"{thing.base.glyph} {thing.name}"[:width], thing.rarity.color)
                r += 1
            if not drops.things and not drops.gold:
                s.text(x, r, "nothing", "#6a6258")


__all__ = ["FIELDS", "LootEditor"]
