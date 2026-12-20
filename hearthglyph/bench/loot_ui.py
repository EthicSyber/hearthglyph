"""The loot gallery: open chests, see what rarities and affixes come out, and what the odds are.

    hearthglyph loot

``tab`` chooses the table (a rat, a chest, a boss); ←→ the level; ``[`` ``]`` luck; space
rolls again (the next seed); ↑↓ choose a find to see its stats; ``m`` rolls the table a
thousand times and counts what came out; ``c`` copies the Python for this roll; ``q`` quits.
"""
from __future__ import annotations

from collections import Counter

from ..engine.loot import Forge, LootTable, sample_forge, sample_tables
from ..term import Key, Scene, Surface, key_hints


class LootScene(Scene):
    """The loot gallery (see the module's notes)."""
    animated = False

    def __init__(self, seed: int = 1, forge: Forge | None = None, tables: dict[str, LootTable] | None = None):
        self.forge = forge or sample_forge()
        self.tables = tables or {k: v for k, v in sample_tables().items() if k != "gear"}
        self.names = list(self.tables)
        self.table = self.names.index("chest") if "chest" in self.names else 0
        self.seed, self.level, self.luck = seed, 1, 0.0
        self.chosen = 0
        self.many: Counter | None = None
        self.opened = 0
        self.roll()

    @property
    def name(self) -> str:
        return self.names[self.table]

    def roll(self) -> None:
        self.drops = self.tables[self.name].roll(self.forge, self.seed, self.level, self.luck)
        self.chosen = min(self.chosen, max(0, len(self.drops) - 1))
        self.opened += 1

    def roll_many(self, n: int = 1000) -> Counter:
        """Roll the table ``n`` times (seeds after this one) and count rarities, gold and finds."""
        c: Counter = Counter()
        t = self.tables[self.name]
        for i in range(n):
            d = t.roll(self.forge, self.seed * 100_000 + i, self.level, self.luck)
            c["rolls"] += 1
            c["gold"] += d.gold
            c["finds"] += len(d)
            for x in d:
                c[x.rarity.name if x.base.stack == 1 else "piles"] += 1
        self.many = c
        return c

    def python(self) -> str:
        return (f"sample_tables()[{self.name!r}].roll(sample_forge(), {self.seed}, level={self.level}"
                + (f", luck={self.luck:g}" if self.luck else "") + ")")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k == "tab":
            self.table = (self.table + 1) % len(self.names)
            self.many = None
            self.roll()
        elif k in ("space", "n"):
            self.seed += 1
            self.roll()
        elif k == "b":
            self.seed -= 1
            self.roll()
        elif k in ("left", "right"):
            self.level = max(1, min(20, self.level + (1 if k == "right" else -1)))
            self.many = None
            self.roll()
        elif k in ("[", "]"):
            self.luck = round(max(0.0, min(3.0, self.luck + (0.25 if k == "]" else -0.25))), 2)
            self.many = None
            self.roll()
        elif k in ("up", "down") and self.drops.things:
            self.chosen = (self.chosen + (1 if k == "down" else -1)) % len(self.drops.things)
        elif k == "m":
            self.roll_many()
        elif k == "c":
            self.app.copy(self.python())
            self.app.toast("Copied the Python", "good", 1.5)
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    # ------------------------------------------------------------------ draw
    def colour(self, rarity: str) -> str:
        for r in self.forge.rarities:
            if r.name == rarity:
                return r.color
        return "#c8c0b0"

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.text(0, 0, " " * W, "on #10141c")
        tabs = "  ".join(f"[{n}]" if i == self.table else n for i, n in enumerate(self.names))
        s.text(1, 0, f"Loot · {tabs} · level {self.level} · luck {self.luck:g} · seed {self.seed}"[:W - 2],
               "#c8c0b0 on #10141c")
        left = min(44, W // 2)
        s.text(1, 2, f"The {self.name} dropped:", "bold #ffd27a")
        row = 3
        if self.drops.gold:
            s.text(3, row, f"$ {self.drops.gold} gold", "#ffd27a")
            row += 1
        if not self.drops.things and not self.drops.gold:
            s.text(3, row, "nothing at all", "#7a7468")
        for i, x in enumerate(self.drops.things):
            if row >= H - 12:
                break
            on = i == self.chosen
            s.text(1, row, "›" if on else " ", "bold #ffd27a")
            s.text(3, row, f"{x.base.glyph} {x.name}"[:left - 4], ("bold " if on else "") + x.rarity.color)
            row += 1
        if self.drops.things:
            x = self.drops.things[self.chosen]
            row += 1
            for j, line in enumerate(x.lines()):
                if row + j >= H - 9:
                    break
                style = x.rarity.color if j == 0 else "#a8a090"
                s.text(3, row + j, line[:left - 4], style)
            if x.affixes:
                r = row + len(x.lines())
                for a, nums in x.affixes:
                    if r >= H - 9:
                        break
                    rolled = ", ".join(f"{k} {v:+d}" for k, v in nums.items())
                    s.text(5, r, f"{a.name} ({a.kind}): {rolled}"[:left - 6], "#6a6258")
                    r += 1
        self.draw_odds(s, left + 2, 2, W - left - 3, H - 4)
        key_hints(s, H - 1, [("tab", "table"), ("←→", "level"), ("[ ]", "luck"), ("space", "roll"), ("↑↓", "find"),
                             ("m", "×1000"), ("c", "copy"), ("q", "quit")], 1)

    def draw_odds(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        s.text(x, y, "Rarity of each find", "bold #ffd27a")
        ch = self.forge.chances(self.level, self.luck + self.tables[self.name].luck)
        bar_w = max(6, width - 24)
        for i, r in enumerate(self.forge.rarities):
            p = ch.get(r.name, 0.0)
            filled = int(round(p * bar_w))
            s.text(x, y + 1 + i, f"{r.name:<10}", r.color if p else "#4a4440")
            s.text(x + 11, y + 1 + i, "█" * filled + "░" * (bar_w - filled), r.color if p else "#3a3430")
            note = f"{p * 100:4.1f}%" if p else f"from {r.level}"
            s.text(x + 12 + bar_w, y + 1 + i, note, "#a8a090")
        r0 = y + 2 + len(self.forge.rarities)
        s.text(x, r0, "Each roll", "bold #ffd27a")
        t = self.tables[self.name]
        rolls = f"{t.rolls[0]}–{t.rolls[1]}" if isinstance(t.rolls, tuple) else str(t.rolls)
        s.text(x, r0 + 1, f"{rolls} roll{'s' * (rolls != '1')}" + (f", +{len(t.always)} always" if t.always else "")
               + (f", luck +{t.luck:g}" if t.luck else ""), "#a8a090")
        for i, (name, p) in enumerate(sorted(t.chances(self.level).items(), key=lambda kv: -kv[1])):
            if r0 + 2 + i >= y + height - 7:
                break
            s.text(x, r0 + 2 + i, f"{p * 100:5.1f}%  {name}"[:width], "#c8c0b0")
        if self.many is not None:
            c = self.many
            base = y + height - 6
            s.text(x, base, f"{c['rolls']} rolls", "bold #ffd27a")
            s.text(x, base + 1, f"{c['finds'] / c['rolls']:.2f} finds and {c['gold'] / c['rolls']:.1f} gold a roll"[:width],
                   "#a8a090")
            parts = [(r.name, c[r.name]) for r in self.forge.rarities] + [("piles", c["piles"])]
            line, col = base + 2, x
            for name, n in parts:
                if not n:
                    continue
                text = f"{name} {n}  "
                if col + len(text) > x + width:
                    line, col = line + 1, x
                s.text(col, line, text, self.colour(name))
                col += len(text)
        else:
            s.text(x, y + height - 6, "m: roll a thousand times", "#6a6258")


__all__ = ["LootScene"]
