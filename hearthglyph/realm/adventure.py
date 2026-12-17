"""Adventure folders: your own game for the realm, made of map files, sprites and an ``adventure.json``.

An adventure is a folder::

    my-quest/
      adventure.json
      village.json        map files (made with hearthglyph mapedit)
      cellar.json
      art/lamp.json       sprites (made with hearthglyph spriteedit)

and ``adventure.json`` says how they fit together::

    {"format": "hearthglyph-adventure", "version": 1,
     "title": "The Lamplighter's Cellar",
     "intro": "Shown when a new game starts.",
     "areas": {"village": "village.json", "cellar": "cellar.json"},
     "start": "village",
     "exits": [{"from": ["village", 10, 4], "to": ["cellar", 1, 1]}],
     "currency": {"name": "pennies", "one": "penny", "symbol": "¢", "color": "#d8a060"},
     "money": 30,
     "goal": {"defeat": "The Rat King"},
     "sprites": {"lamp": "art/lamp.json"}}

* ``areas`` names each map file (by its path from the folder, or written in). An area's name is
  what exits use; the map's own ``key`` doesn't matter here.
* ``start`` is the area you begin in, at that map's start.
* ``exits`` join two places, both ways unless ``"one_way": true``. Each end must be stairs or a
  cave (:data:`EXIT_TILES`), since walking onto those is what takes you through; a one-way
  exit's far end can be anywhere you can stand.
* ``currency`` and ``money`` are what the party calls its money and how much it starts with.
* ``goal``: defeating the named foe (an ``elite`` in one of the maps) wins the adventure.
* ``items``, ``monsters``, ``quests`` and ``encounters`` are the adventure's own
  (:mod:`hearthglyph.realm.content`), used like the game's.
* ``rules`` changes numbers in the battle maths (:class:`~hearthglyph.realm.rules.Rules`), like
  ``{"crit_multiplier": 2.0}``.
* ``sprites`` are shared by every area (an area's own ``sprites`` take precedence).

Play one with ``hearthglyph play my-quest``. :func:`load_adventure` reads and checks a folder,
:func:`check_adventure` lists problems (each ``"error: "`` or ``"warning: "``, like maps), and
:func:`build_world` makes the :class:`~hearthglyph.realm.world.World` the game runs.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from ..errors import CorruptSaveError, HearthErrorGroup, HearthglyphException, SaveVersionError, StorageError, \
    ValidationError
from .world import World

FORMAT = "hearthglyph-adventure"
VERSION = 1
FILE = "adventure.json"


def _exit_tiles() -> tuple[str, ...]:
    from .tiles import TILES
    return tuple(k for k in TILES if TILES[k].has("stairs"))


#: Tiles an exit can be on (walking onto one takes you through).
EXIT_TILES = _exit_tiles()


def find(path: "str | Path") -> Path:
    """The ``adventure.json`` for a folder (or the file itself)."""
    p = Path(path)
    return p / FILE if p.is_dir() else p


def is_adventure(path: "str | Path") -> bool:
    """True for a folder holding an ``adventure.json`` (or such a file)."""
    p = find(path)
    return p.name == FILE and p.is_file()


def load_adventure(path: "str | Path") -> dict[str, Any]:
    """Read and check an adventure folder.

    :raises StorageError: it can't be read
    :raises CorruptSaveError: it isn't an adventure, or isn't valid JSON
    :raises SaveVersionError: it's from a newer version
    :raises HearthErrorGroup: it has errors (each a :class:`~hearthglyph.errors.ValidationError`)
    """
    file = find(path)
    try:
        text = file.read_text("utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {file}", cause=e, path=str(file),
                           hint="give a folder with an adventure.json in it") from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise CorruptSaveError(f"{file.name} isn't valid JSON", cause=e, path=str(file)) from e
    if isinstance(data, dict):
        data["_dir"] = str(file.parent.resolve())
    return parse_adventure(data, file.parent.name)


def parse_adventure(data: Any, name: str = "adventure") -> dict[str, Any]:
    """Check adventure data and fill in defaults (raises like :func:`load_adventure`)."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise CorruptSaveError(f"{name} isn't a hearthglyph adventure", hint=f'it needs "format": "{FORMAT}"')
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise SaveVersionError(f"{name} is from a newer version (adventure format {data.get('version')})")
    data = {"intro": "", "exits": [], "sprites": {}, **data}
    errors = [p[len("error: "):] for p in check_adventure(data) if p.startswith("error: ")]
    if errors:
        raise HearthErrorGroup(f"{name} has {len(errors)} problem{'s' * (len(errors) > 1)}",
                               [ValidationError(e) for e in errors])
    return data


def _area_data(data: dict[str, Any], area: str) -> dict[str, Any]:
    """An area's map data, with the adventure's shared sprites added and its key set to the area's name."""
    from .maps import parse
    src = data["areas"][area]
    folder = Path(data.get("_dir") or ".")
    if isinstance(src, dict):
        m, name, where = copy.deepcopy(src), area, folder
    else:
        file = folder / src
        try:
            text = file.read_text("utf-8")
        except OSError as e:
            raise StorageError(f"couldn't read {src}", cause=e, path=str(file)) from e
        try:
            m = json.loads(text)
        except ValueError as e:
            raise CorruptSaveError(f"{src} isn't valid JSON", cause=e, path=str(file)) from e
        name, where = src, file.parent
    if isinstance(m, dict):
        m.setdefault("_dir", str(where))
        # the adventure's shared sprites, found from the adventure's folder (the map's own win)
        shared = {k: (str(folder / v) if isinstance(v, str) else v) for k, v in (data.get("sprites") or {}).items()}
        m["sprites"] = {**shared, **(m.get("sprites") or {})}
        m["key"] = area
    return parse(m, name)


def _reads(data: dict[str, Any], area: str) -> "dict[str, Any] | str":
    """The area's map data, or why it can't be read."""
    try:
        return _area_data(data, area)
    except HearthErrorGroup as e:
        return "; ".join(x.message for x in e.leaves())
    except HearthglyphException as e:
        return e.message


def check_adventure(data: dict[str, Any]) -> list[str]:
    """Problems with adventure data, each starting ``"error: "`` (it can't be played) or
    ``"warning: "`` (it can, but something's probably wrong)."""
    out: list[str] = []

    def err(msg):
        out.append("error: " + msg)

    def warn(msg):
        out.append("warning: " + msg)
    if not isinstance(data.get("title"), str) or not data["title"].strip():
        err('it needs a "title"')
    areas = data.get("areas")
    if not isinstance(areas, dict) or not areas:
        err('"areas" should name at least one map file, like {"village": "village.json"}')
        return out
    from .content import borrowed, content_problems
    out += content_problems(data)
    maps: dict[str, dict[str, Any]] = {}
    with borrowed(data):                                 # its own items and monsters, for the maps to use
        for name in areas:
            if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                err(f"area name {name!r} should be lower-case letters, digits and _")
                continue
            got = _reads(data, name)
            if isinstance(got, str):
                err(f"area {name!r}: {got}")
            else:
                maps[name] = got
    start = data.get("start")
    if start not in areas:
        err(f'"start" should be one of the areas ({", ".join(map(str, areas))}), not {start!r}')
    from .tiles import TILES
    linked: set[str] = {start} if start in areas else set()
    exits = data.get("exits", [])
    if not isinstance(exits, list):
        err('"exits" should be a list, like [{"from": ["village", 10, 4], "to": ["cellar", 1, 1]}]')
        exits = []
    for i, ex in enumerate(exits, 1):
        if not isinstance(ex, dict) or not all(isinstance(ex.get(k), list) and len(ex[k]) == 3 for k in ("from", "to")):
            err(f'exit {i} should be {{"from": [area, x, y], "to": [area, x, y]}}')
            continue
        for end in ("from", "to"):
            a, x, y = ex[end]
            if a not in areas:
                err(f"exit {i} {end} {a!r}, which isn't one of the areas")
                continue
            m = maps.get(a)
            if m is None:
                continue
            rows, legend = m["rows"], m["legend"]
            if not (isinstance(x, int) and isinstance(y, int) and 0 <= y < len(rows) and 0 <= x < len(rows[0])):
                err(f"exit {i} {end} {a} {x},{y} is off the map ({len(rows[0])}×{len(rows)})")
                continue
            tile = legend.get(rows[y][x])
            if end == "from" or not ex.get("one_way"):
                info = TILES.get(tile)
                if info is None or not info.has("stairs"):
                    err(f"exit {i} {end} {a} {x},{y} is on {tile!r}; exits go on stairs or a cave "
                        f"({', '.join(EXIT_TILES)})")
            elif tile is None or not TILES[tile].walkable:
                err(f"exit {i} arrives in {a} at {x},{y}, which is {tile!r}")
    for _ in range(len(areas)):                          # areas reachable through chains of exits
        for ex in exits:
            if isinstance(ex, dict) and isinstance(ex.get("from"), list) and isinstance(ex.get("to"), list):
                if ex["from"][0] in linked or (not ex.get("one_way") and ex["to"][0] in linked):
                    linked |= {ex["from"][0], ex["to"][0]}
    for name in areas:
        if name not in linked and start in areas:
            warn(f"no exits lead to area {name!r}, so nobody can get there")
    cur = data.get("currency")
    if cur is not None and (not isinstance(cur, dict) or not isinstance(cur.get("name"), str)):
        err('"currency" should look like {"name": "pennies", "one": "penny", "symbol": "¢"}')
    if "money" in data and (not isinstance(data["money"], int) or data["money"] < 0):
        err('"money" should be a whole number, 0 or more')
    if "rules" in data:
        from .rules import rules_problems
        for problem in rules_problems(data["rules"]):
            err(problem)
    goal = data.get("goal")
    if goal is not None:
        foe = goal.get("defeat") if isinstance(goal, dict) else None
        if not isinstance(foe, str):
            err('"goal" should look like {"defeat": "The Rat King"}')
        elif not any(t.get("type") == "elite" and t.get("name") == foe for m in maps.values() for t in m["things"]):
            err(f'the goal is to defeat {foe!r}, but no named foe ("elite") in the maps is called that')
    return out


def build_world(data: dict[str, Any]) -> World:
    """The world for a checked adventure: its areas (with their sprites added to the game's art)
    and the exits between them."""
    from .content import register_content
    from .maps import map_to_area
    register_content(data)                               # its own items, monsters, quests and encounters
    areas, starts = {}, {}
    for name in data["areas"]:
        area, start = map_to_area(_area_data(data, name))
        area.screen = None
        areas[name], starts[name] = area, start
    world = World(areas, data["start"], starts[data["start"]])
    for ex in data.get("exits", []):
        a, ax, ay = ex["from"]
        b, bx, by = ex["to"]
        world.link((a, (ax, ay)), (b, (bx, by)), both=not ex.get("one_way"))
    world.flags["adventure"] = data["title"]
    return world


def setup_party(party, data: dict[str, Any]) -> None:
    """Give the party the adventure's currency and starting money."""
    from .rpg import Currency
    cur = data.get("currency")
    if cur:
        party.currency = Currency(cur["name"], cur.get("one"), cur.get("symbol", "●"), cur.get("color", "#ffd24a"))
    if "money" in data:
        party.money = int(data["money"])


def slug(path: "str | Path") -> str:
    """A name for an adventure's saves: its folder's name and a short hash of where it is."""
    folder = find(path).parent.resolve()
    tag = hashlib.sha1(str(folder).encode("utf-8")).hexdigest()[:6]
    return (re.sub(r"[^a-z0-9]+", "-", folder.name.lower()).strip("-") or "adventure") + "-" + tag


# ======================================================================= a sample to start from
_VILLAGE = [
    "TTTTTTTTTTTTTTTTTTTTTTTT",
    "T,,,,,,,,,,,,,,,,,,,,,nT",
    "T,,,hhh,,,,,,,,,,,,,,,,T",
    "T,,,hwh,,,,,*,,,,,,,,,,T",
    "T,,,,,,,,,,,,,,,&,,,,,,T",
    "T,,,,,,,,*,,,,,,,,,,,,,T",
    "T,,,,,,,,,,,,,,,,,*,,,,T",
    "T,,,,,,,,,,,,,,,,,,,,,,T",
    "TTTTTTTTTTTTTTTTTTTTTTTT",
]
_CELLAR = [
    "####################",
    "#<.......#.........#",
    "#........#.........#",
    "#........+.........#",
    "#........#.........#",
    "#........#.........#",
    "#........#.........#",
    "####################",
]


def _map(key: str, name: str, rows: list[str], kind: str, tier: str, start: list[int], things: list,
         dark: bool = False) -> dict:
    from .maps import DEFAULT_CHARS
    chars = {ch for r in rows for ch in r}
    legend = {c: k for k, c in DEFAULT_CHARS.items() if c in chars}
    return {"format": "hearthglyph-map", "version": 1, "key": key, "name": name, "kind": kind, "dark": dark,
            "tier": tier, "legend": legend, "rows": rows, "start": start, "things": things}


def write_sample(folder: "str | Path", title: str = "The Lamplighter's Cellar") -> list[Path]:
    """Write a small, complete adventure into ``folder``: a village and a cellar joined by a cave,
    a person with a job for you, a lamp sprite, a chest, some monsters and a foe to beat. It's
    the ``adventure`` template of ``hearthglyph new``. Returns the files written."""
    from .maps import dumps
    from .spriteedit import blank_sprite, dumps_sprite
    folder = Path(folder)
    lamp = blank_sprite(5, 7, key="lamp")
    lamp.update(name="Lamp", glow="yF", palette={"k": "#2a1c14", "Y": "#b8862a", "y": "#ffd24a", "F": "#fff0b0"},
                frames=[[".kkk.", "kYYYk", "kyFyk", "kyFyk", "kyyyk", "kYYYk", ".kkk."],
                        [".kkk.", "kYYYk", "kyyyk", "kyFyk", "kyFyk", "kYYYk", ".kkk."]], fps=3)
    rat = blank_sprite(12, 10, key="rat")
    rat.update(name="Cellar Rat", fps=3, palette={"k": "#1a1210", "b": "#6a5040", "B": "#8a6a52", "l": "#a88a70",
                                                  "p": "#d89a9a", "e": "#ff4a3a"},
               frames=[["............", "......pp....", ".....kbbk...", "..kkkbBBBk..", ".kbbbBBBBekp",
                        "kbBBBBBBBBk.", "kbbbbbbbbk..", ".kblllllk...", "pk.b..b.b...", ".pp..kk.kk.."],
                       ["............", "......pp....", ".....kbbk...", "..kkkbBBBk..", ".kbbbBBBBekp",
                        "kbBBBBBBBBk.", "kbbbbbbbbk..", "pkblllllk...", ".p.b.b.b....", ".pp.kk.kk..."]])
    village = _map("village", "Wickmoor", _VILLAGE, "overworld", "meadow", [2, 6], [
        {"type": "npc", "x": 8, "y": 5, "name": "The Lamplighter", "look": "bram", "shop": "lamplighter",
         "lines": ["Rats! The cellar's full of them, and their king has my good lamp.",
                   "The way down is the cave in the north-east corner. Mind yourselves."],
         "dialogue": {"start": "hello", "nodes": {
             "hello": {"branch": [{"if": {"defeated": "The Rat King"}, "go": "thanks"}],
                       "say": ["Rats! The cellar's full of them, and their king has my good lamp.",
                               "The way down is the cave in the north-east corner."],
                       "choices": [
                           {"text": "Tell me about this Rat King.", "go": "king"},
                           {"text": "Any work going?", "if": {"quest": "rats", "is": "new"}, "go": "work"},
                           {"text": "We've thinned out the rats.", "if": {"quest": "rats", "is": "ready"},
                            "do": {"quest": "rats", "do": "turn_in"}, "go": "paid"},
                           {"text": "Got anything for the road?", "if": {"not": {"flag": "lamplighter_gift"}},
                            "do": [{"give": "potion"}, {"set": "lamplighter_gift"}], "go": "gift"},
                           {"text": "We'll get your lamp back."}]},
             "king": {"say": "Big as a dog and twice as mean. He keeps a goblin and his biggest rats about him.",
                      "next": "hello"},
             "work": {"say": "Thin out the rats down there, three of them, and I'll pay in pennies and oil.",
                      "choices": [{"text": "Consider it done.", "do": {"quest": "rats"}, "go": "hello"},
                                  {"text": "Maybe later.", "go": "hello"}]},
             "paid": {"say": "Good riddance. Here, as promised. And a trick of the trade: how to make a lamp's "
                             "light bite.", "do": {"learn": "lamplight"}, "next": "hello"},
             "gift": {"say": "A potion. My last one, so come back in one piece, {hero}."},
             "thanks": {"say": "My lamp! Wickmoor will have light tonight. Thank you, all of you."}}}},
        {"type": "prop", "x": 7, "y": 4, "sprite": "lamp", "text": "A lamp, cold. The Lamplighter's spare."},
        {"type": "monster", "x": 18, "y": 3, "look": "slime", "moves": "wander"},
    ])
    cellar = _map("cellar", "The Cellar", _CELLAR, "dungeon", "cellar", [1, 1], [
        {"type": "prop", "x": 2, "y": 1, "sprite": "lamp", "solid": False, "light": {"radius": 5, "color": "#ffcc66"}},
        {"type": "chest", "x": 3, "y": 6, "item": "potion", "n": 2},
        {"type": "monster", "x": 6, "y": 4, "look": "cellar_rat"},
        {"type": "monster", "x": 13, "y": 2, "look": "goblin", "encounter": ["goblin", "cellar_rat"]},
        {"type": "elite", "x": 17, "y": 5, "name": "The Rat King", "look": "goblin", "glyph": "R",
         "color": "#c8a060", "encounter": ["goblin", "cellar_rat", "cellar_rat"], "tier": "cellar"},
    ], dark=True)
    cellar["events"] = [
        {"when": {"enter": True}, "do": {"say": "Something skitters in the dark. Lots of somethings."}},
        {"when": {"step": [10, 1, 1, 6]}, "if": {"not": {"defeated": "The Rat King"}},
         "do": [{"say": ["Who comes? Who comes for my lamp?", "It's MINE. All the light down here is MINE."],
                 "who": "The Rat King"}, {"shake": 0.4}]},
        {"when": {"open": [3, 6]}, "do": [{"say": "Under the potions, a scrap of paper: \"He keeps the lamp lit "
                                                  "to see by. Rats see better in the dark.\""},
                                          {"set": "read_the_note"}]},
    ]
    adventure = {
        "format": FORMAT, "version": VERSION, "title": title,
        "intro": ("Wickmoor's Lamplighter has a problem: rats in the cellar, and a Rat King who stole "
                  "the good lamp. Talk to the Lamplighter, then find the way down."),
        "areas": {"village": "village.json", "cellar": "cellar.json"},
        "start": "village",
        "exits": [{"from": ["village", 22, 1], "to": ["cellar", 1, 1]}],
        "currency": {"name": "pennies", "one": "penny", "symbol": "¢", "color": "#d8a060"},
        "money": 30,
        "goal": {"defeat": "The Rat King"},
        "sprites": {"lamp": "art/lamp.json", "rat": "art/rat.json"},
        "statuses": {
            "gnawed": {"name": "Gnawed", "color": "#c86a5a", "description": "Bleeding a little each turn.",
                       "hp": -0.04}},
        "abilities": {
            "gnaw": {"name": "Gnaw", "kind": "physical", "target": "enemy", "scale": "light", "dtype": "pierce",
                     "status": "gnawed", "chance": 0.4, "status_turns": 3, "description": "Teeth that keep at it."},
            "lamplight": {"name": "Lamplight", "kind": "magic", "target": "enemies", "scale": "light",
                          "element": "holy", "mp": 5, "description": "A lamp's glow, turned on the dark."}},
        "items": {
            "lamp_oil": {"name": "Lamp Oil", "kind": "consumable", "description": "Restores 25 HP. Smells of smoke.",
                         "heal": 25, "price": 12},
            "rat_spear": {"name": "Rat Spear", "kind": "weapon", "description": "+4 ATK. Pierces.",
                          "stats": {"atk": 4}, "dtype": "pierce", "price": 90}},
        "monsters": {
            "cellar_rat": {"name": "Cellar Rat", "sprite": "rat", "glyph": "r", "color": "#a08060",
                           "stats": {"hp": 28, "atk": 11, "defense": 5, "mag": 2, "res": 4, "spd": 14, "luck": 6},
                           "abilities": ["attack", "attack", "gnaw"], "affinities": {"blunt": "weak", "fire": "weak"},
                           "dtype": "pierce", "exp": 7, "money": 3, "drops": [["lamp_oil", 0.3]], "steal": "lamp_oil"}},
        "quests": {
            "rats": {"title": "Rat Catcher", "giver": "The Lamplighter", "summary": "Thin out the cellar's rats.",
                     "goal": {"defeat": "cellar_rat", "count": 3},
                     "offer": "Thin out the rats down there, three of them, and I'll pay in pennies and oil.",
                     "waiting": "Three rats. They're not hard to find.", "thanks": "Good riddance. Here, as promised.",
                     "after": "Quieter already.", "money": 20, "exp": 20, "items": [["lamp_oil", 2]]}},
        "shops": {
            "lamplighter": {"name": "The Lamplighter's Cupboard", "keeper": "The Lamplighter",
                            "greeting": "Oil, wicks, and a spear I won't be needing.",
                            "stock": ["potion", "lamp_oil", ["rat_spear", "rats"]], "buys": ["consumable"],
                            "sell_rate": 0.5, "locked_note": "The spear's for whoever deals with the rats."}},
        "encounters": {"cellar": {"scale": 1.0, "groups": [[3, ["cellar_rat"]], [2, ["cellar_rat", "cellar_rat"]],
                                                           [1, ["goblin", "cellar_rat"]]]}},
    }
    for m in (village, cellar):
        m["sprites"] = {"lamp": "art/lamp.json"}       # (the cellar's rats come from the adventure: open the folder)
    files = {FILE: json.dumps(adventure, indent=1, ensure_ascii=False) + "\n", "village.json": dumps(village),
             "cellar.json": dumps(cellar), "art/lamp.json": dumps_sprite(lamp), "art/rat.json": dumps_sprite(rat)}
    written = []
    try:
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
            written.append(path)
    except OSError as e:
        raise StorageError(f"couldn't write the adventure in {folder}", cause=e, hint=str(e)) from e
    return written


__all__ = ["FORMAT", "VERSION", "FILE", "EXIT_TILES", "write_sample", "find", "is_adventure", "load_adventure", "parse_adventure",
           "check_adventure", "build_world", "setup_party", "slug"]
