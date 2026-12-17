"""An adventure's own statuses, abilities, items, monsters, quests, shops and encounter tables,
written in its ``adventure.json`` and used like the game's own: in chests and shops, in
conversations, on the map and in battles.

::

    "statuses": {
      "soaked": {"name": "Soaked", "color": "#6fb8ff", "description": "Slower, and lightning hurts.",
                 "speed": 0.8, "taken": {"magic": 1.25}},
      "burning": {"name": "Burning", "color": "#ff7a3a", "hp": -0.08}},
    "abilities": {
      "rat_bite": {"name": "Rat Bite", "kind": "physical", "target": "enemy", "scale": "light",
                   "dtype": "pierce", "status": "poison", "chance": 0.3},
      "drench": {"name": "Drench", "kind": "status", "target": "enemies", "mp": 4, "status": "soaked",
                 "status_turns": 3, "description": "Soak every foe."}},

    "items": {
      "lamp_oil": {"name": "Lamp Oil", "kind": "consumable", "description": "Restores 25 HP.",
                   "heal": 25, "price": 12},
      "rat_spear": {"name": "Rat Spear", "kind": "weapon", "description": "+4 ATK", "stats": {"atk": 4},
                    "dtype": "pierce", "price": 90}},
    "monsters": {
      "cellar_rat": {"name": "Cellar Rat", "look": "bat", "glyph": "r", "color": "#a08060",
                     "stats": {"hp": 30, "atk": 11, "defense": 5, "mag": 2, "res": 4, "spd": 14, "luck": 6},
                     "abilities": ["attack", "bite"], "affinities": {"blunt": "weak", "fire": "weak"},
                     "dtype": "pierce", "exp": 7, "money": 4, "drops": [["lamp_oil", 0.3]]}},
    "quests": {
      "rats": {"title": "Rat Catcher", "giver": "The Lamplighter", "summary": "Thin out the rats.",
               "goal": {"defeat": "cellar_rat", "count": 4},
               "offer": "...", "waiting": "...", "thanks": "...", "after": "...",
               "money": 20, "exp": 30, "items": [["lamp_oil", 2]]}},
    "encounters": {"cellar": {"scale": 1.0, "groups": [[3, ["cellar_rat"]], [1, ["cellar_rat", "cellar_rat"]]]}},
    "shops": {
      "lamplighter": {"name": "The Lamplighter's Cupboard", "keeper": "The Lamplighter",
                      "greeting": "Oil, wicks, and a spear I won't be needing.",
                      "stock": ["potion", "lamp_oil", ["rat_spear", "rats"]], "buys": ["consumable"],
                      "sell_rate": 0.5, "locked_note": "The spear's for whoever deals with the rats."}}

A status says what it does each turn (``hp`` and ``mp``, shares of the maximum, negative to lose
them), to stats (``stats``, multipliers), to speed (``speed``), whether it loses its holder turns
(``skip``; ``wake`` to end when hit), what it does to damage taken (``taken``: ``physical`` and
``magic`` multipliers), and whether it's ``harmful`` (true unless said otherwise). An ability has
the fields of the game's own (:class:`~hearthglyph.realm.rpg.Ability`; see *How battles work
out*); monsters use them, and a conversation or event teaches them to the party with
``{"learn": "drench", "who": "Wren"}``.

A monster looks like one of the game's (``look``: its battle art, and how it's drawn on the map)
or is drawn with one of the adventure's ``sprites`` (``sprite``). Its ``abilities`` are any of
the game's; ``affinities`` say ``weak``, ``resist``, ``immune`` or ``absorb`` (or a number) for
elements, attack types and ``physical``; ``ai`` is ``basic``, ``healer``, ``boss`` or ``clever``
(heals a badly hurt ally, hits a hero's weakness). ``tactics``, ``phases`` and ``reactions`` say
how it fights (:mod:`hearthglyph.realm.tactics`). A quest's
goal is ``{"defeat": monster, "count": n}``, ``{"slay": "a named foe"}`` or ``{"find": key_item}``.
An encounter table is a tier a map can name (its ``"tier"``), so its wandering monsters come
from it. A shop sells its ``stock`` (an item, or ``[item, quest]`` for one held back until that
quest is done) at the items' prices, and buys back the ``kinds`` of item in ``buys`` at
``sell_rate`` of the price; a person keeps it with ``"shop": "lamplighter"`` in the map, or a
conversation opens it with ``{"shop": "lamplighter"}``.

Names are the adventure's own: one of the game's can't be redefined. :func:`register_content`
adds them (and takes out the last adventure's); :func:`borrowed` adds them only for as long as
something (checking) needs them. :func:`content_problems` explains anything wrong.
"""
from __future__ import annotations

import contextlib
import re
from typing import Any, Iterator

from .bestiary import BESTIARY, ENCOUNTERS, TIER_SCALE, Template
from .quests import QUESTS, Quest
from .rpg import (ABILITIES, ABSORB, ELEMENTS, IMMUNE, ITEMS, RESIST, STATUS_EFFECTS, STATUSES, WEAK, Ability, Item,
                  StatusEffect)
from .rules import SCALE

__all__ = ["register_content", "unregister_content", "borrowed", "content_problems", "ITEM_FIELDS",
           "MONSTER_FIELDS", "QUEST_FIELDS", "SHOP_FIELDS", "STATUS_FIELDS", "ABILITY_FIELDS", "ITEM_KINDS", "AFFINITY_WORDS", "SECTIONS"]

#: The parts of an adventure.json this module reads.
SECTIONS = ("statuses", "abilities", "items", "monsters", "quests", "shops", "encounters")

ITEM_KINDS = ("consumable", "weapon", "armor", "accessory", "key")
ITEM_FIELDS = {"name", "kind", "description", "target", "heal", "mp", "revive", "cures", "damage", "element",
               "status", "stats", "price", "glyph", "dtype", "ranged"}
MONSTER_FIELDS = {"name", "look", "sprite", "glyph", "color", "stats", "abilities", "affinities", "dtype", "exp",
                  "money", "drops", "steal", "ai", "tactics", "phases", "reactions", "row"}
QUEST_FIELDS = {"title", "giver", "summary", "goal", "offer", "waiting", "thanks", "after", "money", "exp", "items"}
SHOP_FIELDS = {"name", "keeper", "greeting", "stock", "buys", "sell_rate", "locked_note"}
STATUS_FIELDS = {"name", "color", "description", "hp", "mp", "stats", "speed", "skip", "wake", "taken", "harmful"}
ABILITY_FIELDS = {"name", "kind", "target", "power", "scale", "mp", "element", "status", "status_turns", "chance",
                  "cures", "description", "dtype", "accuracy", "crit", "hits", "pierce", "fixed", "percent", "ranged"}
ABILITY_KINDS = ("physical", "magic", "heal", "revive", "status", "steal")
ABILITY_TARGETS = ("enemy", "enemies", "enemy_row", "enemy_spread", "ally", "allies", "self", "ally_dead")
STATUS_STATS = ("atk", "defense", "mag", "res", "spd", "luck")
STAT_NAMES = ("hp", "atk", "defense", "mag", "res", "spd", "luck")
ITEM_STATS = ("hp", "mp", "atk", "defense", "mag", "res", "spd", "luck")
AFFINITY_WORDS = {"weak": WEAK, "resist": RESIST, "immune": IMMUNE, "absorb": ABSORB}
AIS = ("basic", "healer", "boss", "clever")
TARGETS = ("ally", "allies", "enemy", "enemies", "ally_dead")
NAME = re.compile(r"[a-z][a-z0-9_]*")

#: What the current adventure added, so the next one can take it out: (registry, key, what was there).
_ADDED: list[tuple[dict, str, Any]] = []
_BUILTIN: dict[int, frozenset[str]] = {}


def _builtin(reg: dict) -> frozenset[str]:
    """The game's own names in a registry (anything an adventure added isn't)."""
    if id(reg) not in _BUILTIN:
        _BUILTIN[id(reg)] = frozenset(reg) - {k for r, k, _ in _ADDED if r is reg}
    return _BUILTIN[id(reg)]


# ------------------------------------------------------------------- checking
def content_problems(data: dict[str, Any]) -> list[str]:
    """Everything wrong with an adventure's statuses, abilities, items, monsters, quests, shops
    and encounters (as ``"error: ..."`` lines). Names can refer to each other and to the game's
    own: its statuses and abilities are added while the rest is checked."""
    out = _battle_problems(data)
    log: list = []
    try:
        bad = {key for kind, sec in (("status", "statuses"), ("ability", "abilities"))
               for key in (data.get(sec) or {} if isinstance(data.get(sec), dict) else {})
               if any(f"{kind} {key!r}" in p for p in out)}
        _add_battle(data, log, skip=bad)                 # the good ones, so the rest isn't blamed for them
        out += _problems(data)
    finally:
        _undo(log)
    return out


def _checker(out: list[str]):
    err = lambda m: out.append("error: " + m)                    # noqa: E731

    def named(kind: str, key: Any, builtin: frozenset[str]) -> bool:
        if not isinstance(key, str) or not NAME.fullmatch(key):
            err(f"{kind} {key!r}: names are lower-case letters, digits and _")
            return False
        if key in builtin:
            err(f"{kind} {key!r} is one of the game's own: give yours another name")
            return False
        return True

    def number(where: str, v: Any, whole: bool = True, most: float | None = None, least: float = 0) -> None:
        ok = isinstance(v, int) if whole else isinstance(v, (int, float))
        if isinstance(v, bool) or not ok or v < least or (most is not None and v > most):
            err(f"{where} must be {'a whole number' if whole else 'a number'}, {least:g} or more"
                + (f" (up to {most:g})" if most is not None else ""))

    def fields(where: str, spec: dict, allowed: set[str]) -> None:
        import difflib
        for k in sorted(set(spec) - allowed):
            close = difflib.get_close_matches(k, allowed, 1)
            err(f"{where}: unknown field {k!r}" + (f" (did you mean {close[0]!r}?)" if close else ""))
    return err, named, number, fields


def _battle_problems(data: dict[str, Any]) -> list[str]:
    """What's wrong with an adventure's statuses and abilities."""
    out: list[str] = []
    err, named, number, fields = _checker(out)
    statuses = data.get("statuses") or {}
    abilities = data.get("abilities") or {}
    for field, got in (("statuses", statuses), ("abilities", abilities)):
        if not isinstance(got, dict):
            err(f'"{field}" maps names to what they are')
    statuses = statuses if isinstance(statuses, dict) else {}
    abilities = abilities if isinstance(abilities, dict) else {}
    for key, st in statuses.items():
        if not named("status", key, _builtin(STATUSES)):
            continue
        w = f"status {key!r}"
        if not isinstance(st, dict):
            err(f'{w} should say what it does: {{"name": ..., "hp": -0.1}}')
            continue
        fields(w, st, STATUS_FIELDS)
        if not isinstance(st.get("name"), str) or not st["name"]:
            err(f'{w} needs a "name"')
        if "color" in st and not (isinstance(st["color"], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", st["color"])):
            err(f'{w}: "color" is like "#ff7a3a"')
        for k in ("hp", "mp"):
            if k in st:
                number(f"{w}'s {k!r}", st[k], whole=False, most=1, least=-1)
        if "speed" in st:
            number(f"{w}'s 'speed'", st["speed"], whole=False, most=4)
        for k in ("skip", "wake", "harmful"):
            if k in st and not isinstance(st[k], bool):
                err(f'{w}: "{k}" is true or false')
        if st.get("wake") and not st.get("skip"):
            err(f'{w}: "wake" goes with "skip" (they wake when hit)')
        stats = st.get("stats", {})
        if not isinstance(stats, dict) or any(k not in STATUS_STATS or isinstance(v, bool) or
                                              not isinstance(v, (int, float)) or v < 0 for k, v in stats.items()):
            err(f'{w}: "stats" multiplies {", ".join(STATUS_STATS)}, like {{"atk": 1.25}}')
        taken = st.get("taken", {})
        if not isinstance(taken, dict) or any(k not in ("physical", "magic") or isinstance(v, bool) or
                                              not isinstance(v, (int, float)) or v < 0 for k, v in taken.items()):
            err(f'{w}: "taken" multiplies physical and magic damage, like {{"magic": 1.5}}')
    known_statuses = set(_builtin(STATUSES)) | set(statuses)
    for key, ab in abilities.items():
        if not named("ability", key, _builtin(ABILITIES)):
            continue
        w = f"ability {key!r}"
        if not isinstance(ab, dict):
            err(f'{w} should say what it does: {{"name": ..., "kind": "magic", ...}}')
            continue
        fields(w, ab, ABILITY_FIELDS)
        if not isinstance(ab.get("name"), str) or not ab["name"]:
            err(f'{w} needs a "name"')
        if ab.get("kind") not in ABILITY_KINDS:
            err(f'{w}: "kind" is one of {", ".join(ABILITY_KINDS)}')
        if ab.get("target") not in ABILITY_TARGETS:
            err(f'{w}: "target" is one of {", ".join(ABILITY_TARGETS)}')
        if ab.get("element", "none") not in ELEMENTS:
            err(f'{w}: "element" is one of {", ".join(ELEMENTS)}')
        if ab.get("dtype", "") not in ("", "slash", "pierce", "blunt"):
            err(f'{w}: "dtype" is slash, pierce or blunt')
        if "scale" in ab and ab["scale"] not in SCALE:
            err(f'{w}: "scale" is one of {", ".join(SCALE)}')
        if "power" in ab and "scale" in ab:
            err(f'{w}: give "power" or "scale", not both')
        if ab.get("kind") in ("physical", "magic") and not any(k in ab for k in ("power", "scale", "fixed", "percent")):
            err(f'{w}: say how hard it hits with "scale" (light … massive) or "power"')
        if ab.get("kind") == "status" and not ab.get("status") and not ab.get("cures"):
            err(f'{w}: a status ability gives a "status" or "cures" some')
        if ab.get("status") is not None and ab["status"] not in known_statuses:
            err(f"{w}: unknown status {ab['status']!r}")
        cures = ab.get("cures", [])
        if not isinstance(cures, list) or any(c not in known_statuses for c in cures):
            err(f'{w}: "cures" lists statuses')
        for k, most in (("power", None), ("pierce", 1), ("percent", 1), ("chance", 1), ("crit", 1)):
            if k in ab:
                number(f"{w}'s {k!r}", ab[k], whole=False, most=most)
        for k, least in (("mp", 0), ("fixed", 0), ("hits", 1), ("status_turns", 1)):
            if k in ab:
                number(f"{w}'s {k!r}", ab[k], least=least)
        if "accuracy" in ab:
            number(f"{w}'s 'accuracy'", ab["accuracy"], whole=False, most=2)
        if "ranged" in ab and not isinstance(ab["ranged"], bool):
            err(f'{w}: "ranged" is true or false')
        if "description" in ab and not isinstance(ab["description"], str):
            err(f'{w}: "description" is text')
    return out


def _problems(data: dict[str, Any]) -> list[str]:
    from .maps import LOOKS
    out: list[str] = []
    err, named, number, fields = _checker(out)
    items = data.get("items") or {}
    monsters = data.get("monsters") or {}
    quests = data.get("quests") or {}
    encounters = data.get("encounters") or {}
    shops = data.get("shops") or {}
    for field, got in (("items", items), ("monsters", monsters), ("quests", quests), ("encounters", encounters),
                       ("shops", shops)):
        if not isinstance(got, dict):
            err(f'"{field}" maps names to what they are')
    items = items if isinstance(items, dict) else {}
    monsters = monsters if isinstance(monsters, dict) else {}
    quests = quests if isinstance(quests, dict) else {}
    encounters = encounters if isinstance(encounters, dict) else {}
    shops = shops if isinstance(shops, dict) else {}
    known_items = set(_builtin(ITEMS)) | set(items)
    known_monsters = set(_builtin(BESTIARY)) | set(monsters)
    sprites = data.get("sprites") or {}

    for key, it in items.items():
        if not named("item", key, _builtin(ITEMS)):
            continue
        w = f"item {key!r}"
        if not isinstance(it, dict):
            err(f"{w} should say what it is: {{\"name\": ..., \"kind\": ...}}")
            continue
        fields(w, it, ITEM_FIELDS)
        if not isinstance(it.get("name"), str) or not it["name"]:
            err(f'{w} needs a "name"')
        if it.get("kind") not in ITEM_KINDS:
            err(f'{w}: "kind" is one of {", ".join(ITEM_KINDS)}')
        for k in ("heal", "mp", "damage", "price"):
            if k in it:
                number(f"{w}'s {k!r}", it[k])
        if "revive" in it:
            number(f"{w}'s 'revive'", it["revive"], whole=False, most=1)
        if it.get("target", "ally") not in TARGETS:
            err(f'{w}: "target" is one of {", ".join(TARGETS)}')
        if it.get("element", "none") not in ELEMENTS:
            err(f'{w}: "element" is one of {", ".join(ELEMENTS)}')
        if it.get("status") is not None and it["status"] not in STATUSES:
            err(f"{w}: unknown status {it['status']!r}")
        for s in it.get("cures") or []:
            if s not in STATUSES:
                err(f"{w} cures an unknown status {s!r}")
        if "ranged" in it and (not isinstance(it["ranged"], bool) or it.get("kind") != "weapon"):
            err(f'{w}: "ranged" is true or false, on a weapon')
        if it.get("dtype", "slash") not in ("slash", "pierce", "blunt"):
            err(f'{w}: "dtype" is slash, pierce or blunt')
        stats = it.get("stats") or {}
        if not isinstance(stats, dict) or any(k not in ITEM_STATS or not isinstance(v, int) for k, v in stats.items()):
            err(f'{w}: "stats" are whole numbers for {", ".join(ITEM_STATS)}')
        elif it.get("kind") in ("weapon", "armor", "accessory") and not stats:
            err(f"{w}: gear needs \"stats\", like {{\"atk\": 4}}")
        if "glyph" in it and (not isinstance(it["glyph"], str) or len(it["glyph"]) != 1):
            err(f'{w}: "glyph" is one character')

    for key, m in monsters.items():
        if not named("monster", key, _builtin(BESTIARY)):
            continue
        w = f"monster {key!r}"
        if not isinstance(m, dict):
            err(f"{w} should say what it is: {{\"name\": ..., \"stats\": ...}}")
            continue
        fields(w, m, MONSTER_FIELDS)
        if not isinstance(m.get("name"), str) or not m["name"]:
            err(f'{w} needs a "name"')
        stats = m.get("stats")
        if not isinstance(stats, dict) or set(stats) != set(STAT_NAMES) or \
                any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in stats.values()):
            err(f'{w}: "stats" gives whole numbers, 1 or more, for {", ".join(STAT_NAMES)}')
        abilities = m.get("abilities", ["attack"])
        if not isinstance(abilities, list) or not abilities:
            err(f'{w}: "abilities" is a list, like ["attack", "bite"]')
        else:
            for a in abilities:
                if a not in ABILITIES:
                    err(f"{w} has an unknown ability {a!r}")
        for k, v in (m.get("affinities") or {}).items():
            if k not in ELEMENTS and k not in ("slash", "pierce", "blunt", "physical"):
                err(f"{w}: an affinity to {k!r}? (elements, slash, pierce, blunt or physical)")
            if v not in AFFINITY_WORDS and (isinstance(v, bool) or not isinstance(v, (int, float))):
                err(f"{w}: {k} is weak, resist, immune, absorb or a number")
        if m.get("dtype", "blunt") not in ("slash", "pierce", "blunt"):
            err(f'{w}: "dtype" is slash, pierce or blunt')
        if m.get("row", "front") not in ("front", "back"):
            err(f'{w}: "row" is front or back')
        if m.get("ai", "basic") not in AIS:
            err(f'{w}: "ai" is one of {", ".join(AIS)}')
        if m.get("look") is not None and m["look"] not in LOOKS and m["look"] not in _builtin(BESTIARY):
            err(f"{w} looks like {m['look']!r}, which isn't one of the game's monsters")
        if m.get("sprite") is not None and m["sprite"] not in sprites:
            err(f"{w} is drawn with {m['sprite']!r}, which isn't in \"sprites\"")
        for k in ("exp", "money"):
            if k in m:
                number(f"{w}'s {k!r}", m[k])
        for d in m.get("drops") or []:
            if not (isinstance(d, list) and len(d) == 2 and d[0] in known_items and isinstance(d[1], (int, float))
                    and 0 <= d[1] <= 1):
                err(f"{w}: a drop is [item, chance from 0 to 1], not {d!r}")
        if m.get("steal") is not None and m["steal"] not in known_items:
            err(f"{w} can have an unknown item {m['steal']!r} stolen")
        if "glyph" in m and (not isinstance(m["glyph"], str) or len(m["glyph"]) != 1):
            err(f'{w}: "glyph" is one character')
        from .tactics import phases_problems, reactions_problems, tactics_problems
        own = m.get("abilities", ["attack"]) if isinstance(m.get("abilities", ["attack"]), list) else None
        for p in (tactics_problems(m["tactics"], w, own) if "tactics" in m else []) + \
                (phases_problems(m["phases"], w, known_monsters) if "phases" in m else []) + \
                (reactions_problems(m["reactions"], w) if "reactions" in m else []):
            err(p)

    for key, q in quests.items():
        if not named("quest", key, _builtin(QUESTS)):
            continue
        w = f"quest {key!r}"
        if not isinstance(q, dict):
            err(f"{w} should say what it is: {{\"title\": ..., \"goal\": ...}}")
            continue
        fields(w, q, QUEST_FIELDS)
        for k in ("title", "giver", "offer", "waiting", "thanks", "after"):
            if not isinstance(q.get(k), str) or not q[k]:
                err(f"{w} needs {k!r}")
        goal = q.get("goal")
        if not isinstance(goal, dict) or len(set(goal) & {"defeat", "slay", "find"}) != 1:
            err(f'{w}: "goal" is {{"defeat": monster, "count": n}}, {{"slay": name}} or {{"find": item}}')
        elif "defeat" in goal:
            if goal["defeat"] not in known_monsters:
                err(f"{w}: defeat an unknown monster {goal['defeat']!r}")
            number(f"{w}'s goal count", goal.get("count", 1))
        elif "find" in goal and goal["find"] not in known_items:
            err(f"{w}: find an unknown item {goal['find']!r}")
        elif "find" in goal and (items.get(goal["find"], {}).get("kind") if goal["find"] in items
                                  else ITEMS[goal["find"]].kind) != "key":
            err(f"{w}: what you find is a key item (kind \"key\")")
        for k in ("money", "exp"):
            if k in q:
                number(f"{w}'s {k!r}", q[k])
        for pair in q.get("items") or []:
            if not (isinstance(pair, list) and len(pair) == 2 and pair[0] in known_items and isinstance(pair[1], int)):
                err(f"{w}: a reward item is [item, count], not {pair!r}")

    from .shops import GEAR, SHOPS
    known_quests = set(_builtin(QUESTS)) | set(quests)

    def priced(k: str) -> bool:
        if k in items:
            return isinstance(items[k], dict) and isinstance(items[k].get("price"), int) and items[k]["price"] > 0
        return k in ITEMS and ITEMS[k].price > 0
    for key, sh in shops.items():
        if not named("shop", key, _builtin(SHOPS)):
            continue
        w = f"shop {key!r}"
        if not isinstance(sh, dict):
            err(f"{w} should say what it is: {{\"name\": ..., \"stock\": [...]}}")
            continue
        fields(w, sh, SHOP_FIELDS)
        for k in ("name", "keeper", "greeting"):
            if not isinstance(sh.get(k), str) or not sh[k]:
                err(f"{w} needs {k!r}")
        stock = sh.get("stock")
        if not isinstance(stock, list) or not stock:
            err(f'{w}: "stock" lists what it sells, like ["potion", ["rat_spear", "rats"]]')
            stock = []
        for entry in stock:
            k, need = (entry, None) if isinstance(entry, str) else (entry + [None, None])[:2] if isinstance(entry, list) else (None, None)
            if not isinstance(k, str) or (isinstance(entry, list) and len(entry) != 2):
                err(f"{w}: a stock entry is an item, or [item, quest], not {entry!r}")
            elif k not in known_items:
                err(f"{w} sells an unknown item {k!r}")
            elif not priced(k):
                err(f"{w} sells {k!r}, which has no price")
            if need is not None and need not in known_quests:
                err(f"{w} holds {k!r} back for an unknown quest {need!r}")
        kinds = ("consumable", *GEAR, "key")
        buys = sh.get("buys", ["consumable", *GEAR])
        if not isinstance(buys, list) or any(b not in kinds for b in buys):
            err(f'{w}: "buys" lists kinds of item ({", ".join(kinds)})')
        if "sell_rate" in sh:
            number(f"{w}'s 'sell_rate'", sh["sell_rate"], whole=False, most=1)
        if "locked_note" in sh and not isinstance(sh["locked_note"], str):
            err(f'{w}: "locked_note" is some text')

    for tier, table in encounters.items():
        if not isinstance(tier, str) or not NAME.fullmatch(tier):
            err(f"encounter table {tier!r}: names are lower-case letters, digits and _")
            continue
        if tier in _builtin(ENCOUNTERS):
            err(f"encounter table {tier!r} is one of the game's own: give yours another name")
            continue
        w = f"encounter table {tier!r}"
        if not isinstance(table, dict) or not isinstance(table.get("groups"), list) or not table["groups"]:
            err(f'{w} is {{"groups": [[weight, [monsters]], ...]}}')
            continue
        if "scale" in table:
            number(f"{w}'s 'scale'", table["scale"], whole=False)
        for g in table["groups"]:
            if not (isinstance(g, list) and len(g) == 2 and isinstance(g[0], (int, float)) and g[0] > 0
                    and isinstance(g[1], list) and g[1]):
                err(f"{w}: a group is [weight, [monsters]], not {g!r}")
                continue
            for k in g[1]:
                if k not in known_monsters:
                    err(f"{w} has an unknown monster {k!r}")
    return out


# --------------------------------------------------------------- registering
def _item(key: str, it: dict[str, Any]) -> Item:
    kind = it["kind"]
    return Item(key=key, name=it["name"], kind=kind, description=it.get("description", ""),
                target=it.get("target", "ally"), heal=int(it.get("heal", 0)), mp=int(it.get("mp", 0)),
                revive=float(it.get("revive", 0.0)), cures=tuple(it.get("cures") or ()),
                damage=int(it.get("damage", 0)), element=it.get("element", "none"), status=it.get("status"),
                stats=dict(it.get("stats") or {}), slot=kind if kind in ("weapon", "armor", "accessory") else "",
                price=int(it.get("price", 0)), dtype=it.get("dtype", ""), ranged=bool(it.get("ranged", False)),
                glyph=it.get("glyph", {"weapon": "/", "armor": "[", "accessory": "=", "key": "♦"}.get(kind, "!")))


def _monster(key: str, m: dict[str, Any], data: dict[str, Any]) -> tuple[Template, tuple[str, str, str]]:
    from .maps import LOOKS
    look = m.get("look")
    base = BESTIARY.get(look) if look else None
    glyph, color = m.get("glyph"), m.get("color")
    if look in LOOKS:
        _n, g, c = LOOKS[look]
        glyph, color = glyph or g, color or c
    sprite = base.sprite if base is not None else (look or "")
    art_rows = base.art if base is not None else ("(?)",)
    if m.get("sprite"):
        from .maps import load_sprite_for
        from .spriteedit import register_sprite
        spr = load_sprite_for(data, data["sprites"][m["sprite"]])
        sprite = register_sprite({**spr, "key": f"adv_{key}"})
    aff = {k: AFFINITY_WORDS.get(v, v) for k, v in (m.get("affinities") or {}).items()}
    t = Template(m["name"], glyph or "m", color or "#c8a060", dict(m["stats"]), tuple(m.get("abilities", ["attack"])),
                 aff, int(m.get("exp", 5)), int(m.get("money", 5)), tuple(tuple(d) for d in m.get("drops") or ()),
                 m.get("steal"), tuple(art_rows), False, m.get("ai", "basic"), sprite, m.get("dtype", "blunt"),
                 row=m.get("row", "front"), tactics=tuple(m.get("tactics") or ()), phases=tuple(m.get("phases") or ()),
                 reactions=tuple(m.get("reactions") or ()))
    return t, (m["name"], glyph or "m", color or "#c8a060")


def _quest(key: str, q: dict[str, Any]) -> Quest:
    g = q["goal"]
    goal = (("defeat", g["defeat"], int(g.get("count", 1))) if "defeat" in g else
            ("slay", g["slay"]) if "slay" in g else ("find", g["find"]))
    return Quest(key, q["title"], q["giver"], q.get("summary", q["title"]), goal, q["offer"], q["waiting"], q["thanks"],
                 q["after"], int(q.get("money", 0)), int(q.get("exp", 0)), tuple(tuple(p) for p in q.get("items") or ()))


def _shop(key: str, sh: dict[str, Any]):
    from .shops import GEAR, Shop
    stock = tuple((e, None) if isinstance(e, str) else (e[0], e[1]) for e in sh["stock"])
    return Shop(key, sh["name"], sh["keeper"], sh["greeting"], stock, tuple(sh.get("buys", ["consumable", *GEAR])),
                float(sh.get("sell_rate", 0.5)), sh.get("locked_note", ""))


def _status(st: dict[str, Any]) -> StatusEffect:
    return StatusEffect(hp=float(st.get("hp", 0.0)), mp=float(st.get("mp", 0.0)), stats=dict(st.get("stats") or {}),
                        speed=float(st.get("speed", 1.0)), skip=bool(st.get("skip", False)),
                        wake=bool(st.get("wake", False)), taken=dict(st.get("taken") or {}),
                        harmful=bool(st.get("harmful", True)))


def _ability(key: str, ab: dict[str, Any]) -> Ability:
    kw = {k: v for k, v in ab.items() if k in ABILITY_FIELDS and k not in ("cures",)}
    return Ability(key=key, cures=tuple(ab.get("cures") or ()), **kw)


def _add_battle(data: dict[str, Any], log: list, skip: "set[str] | frozenset[str]" = frozenset()) -> None:
    """Add an adventure's statuses and abilities (the rest of its content can use them), but
    not the ones named in ``skip``."""
    for reg in (STATUSES, STATUS_EFFECTS, ABILITIES):
        _builtin(reg)
    statuses = data.get("statuses") if isinstance(data.get("statuses"), dict) else {}
    abilities = data.get("abilities") if isinstance(data.get("abilities"), dict) else {}
    for key, st in statuses.items():
        if key in skip or key in _builtin(STATUSES) or not isinstance(st, dict):
            continue
        _put(STATUSES, key, (st["name"], st.get("color", "#c8a0ff"), st.get("description", "")), log)
        _put(STATUS_EFFECTS, key, _status(st), log)
    for key, ab in abilities.items():
        if key in skip or key in _builtin(ABILITIES) or not isinstance(ab, dict):
            continue
        _put(ABILITIES, key, _ability(key, ab), log)


def _put(reg: dict, key: str, value: Any, log: list) -> None:
    log.append((reg, key, reg.get(key, _MISSING)))
    reg[key] = value


_MISSING = object()


def _add(data: dict[str, Any], log: list) -> None:
    from .maps import LOOKS
    from .shops import SHOPS
    for reg in (ITEMS, BESTIARY, QUESTS, ENCOUNTERS, LOOKS, TIER_SCALE, SHOPS):
        _builtin(reg)
    _add_battle(data, log)
    for key, it in (data.get("items") or {}).items():
        _put(ITEMS, key, _item(key, it), log)
    for key, m in (data.get("monsters") or {}).items():
        t, look = _monster(key, m, data)
        _put(BESTIARY, key, t, log)
        _put(LOOKS, key, look, log)
    for key, q in (data.get("quests") or {}).items():
        _put(QUESTS, key, _quest(key, q), log)
    for key, sh in (data.get("shops") or {}).items():
        _put(SHOPS, key, _shop(key, sh), log)
    for tier, table in (data.get("encounters") or {}).items():
        _put(ENCOUNTERS, tier, [(g[0], list(g[1])) for g in table["groups"]], log)
        _put(TIER_SCALE, tier, float(table.get("scale", 1.0)), log)


def _undo(log: list) -> None:
    for reg, key, old in reversed(log):
        if old is _MISSING:
            reg.pop(key, None)
        else:
            reg[key] = old
    log.clear()


def unregister_content() -> None:
    """Take out what the last adventure added."""
    _undo(_ADDED)


def register_content(data: dict[str, Any]) -> None:
    """Add an (already checked) adventure's items, monsters, quests and encounter tables to the
    game's, in place of the last adventure's."""
    unregister_content()
    _add(data, _ADDED)


@contextlib.contextmanager
def borrowed(data: dict[str, Any]) -> Iterator[None]:
    """The adventure's content added for the length of a ``with`` (to check its maps against),
    then taken out again; anything it can't add is left to :func:`content_problems` to explain."""
    log: list = []
    try:
        if not [p for p in content_problems(data) if p.startswith("error")]:
            _add(data, log)
        yield
    finally:
        _undo(log)
