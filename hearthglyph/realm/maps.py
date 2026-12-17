"""Hand-made maps: a JSON file format for areas, with a loader, a saver and a checker.

Procedural areas come from code (:mod:`hearthglyph.realm.world`); hand-made ones come from map
files, which the map editor (``hearthglyph mapedit``) reads and writes. A map file looks like::

    {
      "format": "hearthglyph-map", "version": 1,
      "key": "vault", "name": "The Drowned Vault", "kind": "dungeon", "dark": true, "tier": "deep1",
      "legend": {"#": "wall", ".": "floor", "<": "stairs_up", "~": "water"},
      "rows": ["#####",
               "#<..#",
               "#####"],
      "start": [1, 1],
      "things": [
        {"type": "chest", "x": 3, "y": 1, "item": "ember_charm"},
        {"type": "monster", "x": 2, "y": 1, "look": "skeleton"},
        {"type": "elite", "x": 2, "y": 1, "name": "The Drowned Knight", "look": "wraith",
         "encounter": ["wraith", "skeleton", "skeleton"], "scale": 1.2},
        {"type": "npc", "x": 2, "y": 1, "name": "Hermit", "lines": ["Mind the water."], "look": "bram"},
        {"type": "npc", "x": 1, "y": 1, "name": "Hollis", "look": "hollis", "inn": 25, "shop": "peddler"},
        {"type": "sign", "x": 2, "y": 1, "text": "Turn back."},
        {"type": "prop", "x": 3, "y": 1, "sprite": "lamp", "text": "The lamp is warm.",
         "light": {"radius": 5, "color": "#ffcc66"}}
      ],
      "sprites": {"lamp": "lamp.json"}
    }

A person (``npc``) can hold a ``dialogue``: a conversation that branches
(:mod:`hearthglyph.realm.dialogue`), written in the thing itself or named from the map's
``dialogues`` (``"dialogues": {"hollis": {"start": ..., "nodes": {...}}}``, then
``"dialogue": "hollis"``).

``events`` say what happens when you step somewhere, arrive, open a chest, a flag is set or a
named foe falls (:mod:`hearthglyph.realm.events`).

Each character in ``rows`` is a tile through ``legend``. ``start`` is where you arrive, and
campfires are rest points that monsters keep away from. A person's ``look`` is one of the
townsfolk (:data:`~hearthglyph.realm.mapart.PEOPLE`: bram, mara, aldric, tobin, wynn, elwen, hask,
orla, hollis, pip); without one they're drawn as a person in their ``color``. A person with a
``shop`` (a key in :data:`~hearthglyph.realm.shops.SHOPS`: remedies, forge, peddler) trades, one
with an ``inn`` price gives the party a bed for the night (everyone restored, and you wake up
there if the party falls), and one with a ``quest`` (a key in
:data:`~hearthglyph.realm.quests.QUESTS`) offers it.
Anything but a sign can give off ``light``: ``true``, or any of ``radius`` (in tiles),
``color``, ``intensity`` (1 is a lamp; up to 3) and ``flicker`` (0 to 1). In a ``dark`` map
the party sees what's lit, so a lamp can be seen from across a dark room.

``sprites`` names pixel sprites the map uses: a sprite file (made with ``hearthglyph spriteedit``)
by its path from the map file's folder, or the sprite data itself, written in. Monsters, named
foes and people take ``"sprite": NAME`` to be drawn with one (a monster's or foe's also leads its
battle), and a ``prop`` is a sprite that just stands there: a lamp, a statue, a barrel. Props
block the way unless ``"solid": false``, and say their ``text``, if they have one, when bumped.
Sprites are added to the game's art under the map's name (``map_vault_lamp``), so a map can't
replace the game's own.

``tiles`` adds tiles of the map's own, drawn with a sprite (best 8×8; it's scaled to the zoom),
which the legend can then use by name::

      "tiles": {"moss": {"sprite": "moss.json", "name": "Mossy stone", "walkable": true,
                         "joins": true, "ground": "floor", "glyph": "%", "color": "#6a8a4a"}}

``sprite`` is a name in ``sprites``, a sprite file's path, or the sprite itself; with more than
one frame the tile is animated, at the sprite's ``fps``. ``walkable`` (default true) says if it can
be walked on, and ``see_through`` (default: the same) if it blocks sight. ``joins`` draws an edge
where it meets other tiles, as water, lava and bog do. Where the sprite is see-through, the
``ground`` tile (default floor) shows. ``glyph`` and ``color`` are for the character map.
"""
from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path
from typing import Any

from ..errors import (CorruptSaveError, HearthErrorGroup, HearthglyphException, HearthValueError, SaveVersionError,
                      StorageError, ValidationError)
from ..term.store import atomic_write
from .geometry import Vec
from .rpg import ITEMS
from .tilemap import TileMap
from .tiles import TILES
from .world import Area, Chase, Entity, Wander, chest, elite, npc

FORMAT = "hearthglyph-map"
VERSION = 1
KINDS = ("dungeon", "overworld")

# Readable default characters for the common tiles; anything else gets a spare character.
DEFAULT_CHARS = {
    "wall": "#", "floor": ".", "cracked": "%", "door": "+", "door_open": "'", "locked": "L", "sealed": "v",
    "stairs_down": ">", "stairs_up": "<", "lava": "=", "rubble": ":", "brazier": "Y", "grass": ",",
    "tall_grass": '"', "flowers": "*", "tree": "T", "pine": "P", "water": "~", "shallows": "-", "sand": "_",
    "path": "`", "bridge": "H", "rock": "o", "mountain": "^", "cave": "n", "campfire": "&", "sign": "?",
    "house": "h", "roof": "r", "window": "w", "fence": "f", "crops": "c", "anvil": "a", "well": "O",
    "grave": "g", "graveyard": ";", "ruin": "R", "chapel_floor": "q", "bog": "b", "dead_tree": "d",
    "reeds": "i", "ash": "s", "ember_vent": "e", "void": " ",
}
_SPARE = "ABCDEFGIJKMNQSUVWXZjklmptuxyz0123456789@$!/()[]{}|\\"

# What monsters look like on the map, by the bestiary key their battles start from.
LOOKS = {
    "slime": ("Slime", "o", "#ff9a5a"), "bat": ("Bat", "w", "#c08aff"), "goblin": ("Goblin", "g", "#8fd06a"),
    "fungus": ("Spore Cap", "f", "#d0a0ff"), "skeleton": ("Skeleton", "z", "#e8e0d4"),
    "wisp": ("Wisp", "*", "#ffe14a"), "ogre": ("Ogre", "O", "#c08a4a"), "shaman": ("Shaman", "G", "#6fd0b0"),
    "shade": ("Shade", "S", "#9a88e8"), "wraith": ("Wraith", "W", "#7a6ab0"),
    "abomination": ("Abomination", "A", "#a8c070"), "golem": ("Slag Golem", "Q", "#8a7e74"),
}
TIERS = ("meadow", "fields", "forest", "graves", "marsh", "mine", "deep1", "deep2")
THING_TYPES = ("chest", "monster", "elite", "npc", "sign", "prop")


def legend_for(keys: set[str]) -> dict[str, str]:
    """A character for every tile key used: the defaults where possible, spares for the rest."""
    used: dict[str, str] = {}
    taken = set()
    for k in sorted(keys, key=lambda k: (k not in DEFAULT_CHARS, k)):
        ch = DEFAULT_CHARS.get(k)
        if ch is None or ch in taken:
            ch = next((c for c in _SPARE if c not in taken), None)
            if ch is None:
                raise HearthValueError("too many different tiles for one map (the most is about 110)")
        used[k] = ch
        taken.add(ch)
    return {ch: k for k, ch in used.items()}


# ======================================================================= writing
def area_to_map(area: Area, start: Vec | None = None) -> dict[str, Any]:
    """A map file's data for an area (the inverse of :func:`map_to_area`)."""
    m = area.map
    names = getattr(area, "tile_names", {}) or {}
    legend = legend_for({names.get(k, k) for k in set(m.tiles)})
    char = {k: ch for ch, k in legend.items()}
    rows = ["".join(char[names.get(m.key(x, y), m.key(x, y))] for x in range(m.width)) for y in range(m.height)]
    things: list[dict[str, Any]] = []
    for e in area.entities:
        t = entity_to_thing(e)
        if t is not None:
            things.append(t)
    for p, text in area.signs.items():
        things.append({"type": "sign", "x": p.x, "y": p.y, "text": text})
    if start is None:
        start = next((Vec(x, y) for y in range(m.height) for x in range(m.width)
                      if m.key(x, y) == "stairs_up"), None) or next(
            (Vec(x, y) for y in range(m.height) for x in range(m.width) if m.walkable(x, y)), Vec(0, 0))
    out = {"format": FORMAT, "version": VERSION, "key": area.key, "name": area.name, "kind": area.kind,
           "dark": area.dark, "tier": area.tier, "legend": legend, "rows": rows, "start": [start.x, start.y],
           "things": things}
    if getattr(area, "sprites", None):
        out["sprites"] = dict(area.sprites)
    if getattr(area, "dialogues", None):
        out["dialogues"] = dict(area.dialogues)
    if getattr(area, "events", None):
        out["events"] = list(area.events)
    if getattr(area, "tiles", None):
        out["tiles"] = dict(area.tiles)
    return out


def entity_to_thing(e: Entity) -> dict[str, Any] | None:
    """A map-file thing for an entity (None for kinds maps don't hold, such as the boss)."""
    t = _entity_to_thing(e)
    if t is not None and e.data.get("sprite_name"):
        t["sprite"] = e.data["sprite_name"]
    if t is not None and e.data.get("light"):
        t["light"] = dict(e.data["light"])
    return t


#: What a thing's ``"light"`` holds, and the defaults.
LIGHT_DEFAULTS = {"radius": 4.0, "color": "#ffd08a", "intensity": 1.0, "flicker": 0.3}


def light_spec(value: Any) -> dict[str, Any]:
    """A thing's ``"light"`` with the defaults filled in (``true`` means all defaults)."""
    spec = dict(LIGHT_DEFAULTS)
    if isinstance(value, dict):
        spec.update({k: value[k] for k in LIGHT_DEFAULTS if k in value})
    return spec


def _check_light(value: Any, where: str, err) -> None:
    if value is True:
        return
    if not isinstance(value, dict):
        err(f"{where} has a light that isn't true or {{\"radius\": …, \"color\": …}}")
        return
    for k in value:
        if k not in LIGHT_DEFAULTS:
            err(f"{where} has a light with an unknown {k!r} (radius, color, intensity, flicker)")
    limits = {"radius": (0.5, 24), "intensity": (0, 3), "flicker": (0, 1)}
    for k, (lo, hi) in limits.items():
        v = value.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi):
            err(f"{where} has a light {k} that isn't a number from {lo} to {hi}: {v!r}")
    c = value.get("color")
    if c is not None and not (isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c)):
        err(f"{where} has a light colour that isn't #rrggbb: {c!r}")


def _entity_to_thing(e: Entity) -> dict[str, Any] | None:
    base = {"x": e.pos.x, "y": e.pos.y}
    if e.kind == "prop":
        t = {"type": "prop", **base, "name": e.name}
        if e.data.get("text"):
            t["text"] = e.data["text"]
        if not e.blocks:
            t["solid"] = False
        return t
    if e.kind == "chest":
        t = {"type": "chest", **base, "item": e.data.get("item")}
        if e.data.get("n", 1) != 1:
            t["n"] = e.data["n"]
        return t
    if e.kind == "monster":
        look = e.data.get("look") or e.data.get("sprite") or next(
            (k for k, v in LOOKS.items() if v[0] == e.name.rstrip("s") or v[0] == e.name), None)
        t = {"type": "monster", **base, "look": look or "slime", "tier": e.tier}
        if e.data.get("encounter"):
            t["encounter"] = list(e.data["encounter"])
        if isinstance(e.brain, Wander):
            t["moves"] = "wander"
        return t
    if e.kind == "elite":
        look = e.data.get("look") or e.data.get("sprite") or next(
            (k for k, v in LOOKS.items() if v[1] == e.glyph), "wraith")
        return {"type": "elite", **base, "name": e.name, "look": look, "glyph": e.glyph, "color": e.color,
                "encounter": list(e.data.get("encounter", [])), "tier": e.tier, "scale": e.data.get("scale", 1.0)}
    if e.kind == "npc":
        t = {"type": "npc", **base, "name": e.name, "lines": list(e.data.get("lines") or [])}
        if e.data.get("dialogue"):
            t["dialogue"] = e.data.get("dialogue_ref") or e.data["dialogue"]
        for k in ("quest", "portrait", "gift", "look", "shop"):
            if e.data.get(k):
                t[k] = e.data[k]
        if e.data.get("inn") is not None:
            t["inn"] = e.data["inn"]
        if e.glyph != "☺":
            t["glyph"] = e.glyph
        if e.color != "#ffd27a":
            t["color"] = e.color
        return t
    return None


def dumps(data: dict[str, Any]) -> str:
    """Map data as JSON with one row per line, so maps read (and diff) like pictures."""
    head = {k: v for k, v in data.items()
            if k not in ("rows", "things", "legend", "dialogues", "events") and not k.startswith("_")}
    parts = [json.dumps(head, ensure_ascii=False)[:-1]]
    legend = json.dumps(data["legend"], ensure_ascii=False, sort_keys=True)
    rows = ",\n  ".join(json.dumps(r, ensure_ascii=False) for r in data["rows"])
    things = ",\n  ".join(json.dumps(t, ensure_ascii=False) for t in data.get("things", []))
    tail = ""
    if data.get("events"):                        # one event to a line
        evs = ",\n  ".join(json.dumps(e, ensure_ascii=False) for e in data["events"])
        tail += f',\n "events": [\n  {evs}\n ]'
    if data.get("dialogues"):                     # conversations read better laid out
        talk = json.dumps(data["dialogues"], ensure_ascii=False, indent=2).replace("\n", "\n ")
        tail += f',\n "dialogues": {talk}'
    return (parts[0] + f',\n "legend": {legend},\n "rows": [\n  {rows}\n ],\n "things": [\n  {things}\n ]{tail}\n}}\n')


def save_map(path: "str | Path", data: "dict[str, Any] | Area") -> Path:
    """Write a map file (safely: the old file stays until the new one is complete)."""
    if isinstance(data, Area):
        data = area_to_map(data)
    problems = check(data)
    errors = [p for p in problems if p.startswith("error:")]
    if errors:
        raise HearthErrorGroup("the map can't be saved", [ValidationError(e[7:]) for e in errors])
    return atomic_write(Path(path), dumps(data))


# ======================================================================= reading
def load_map(path: "str | Path") -> dict[str, Any]:
    """Read and check a map file.

    :raises StorageError: the file can't be read
    :raises CorruptSaveError: it isn't a map file, or its JSON is broken
    :raises SaveVersionError: it's from a newer version
    :raises HearthErrorGroup: it has errors (each a :class:`ValidationError`)
    """
    path = Path(path)
    try:
        text = path.read_text("utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise CorruptSaveError(f"{path.name} isn't valid JSON", cause=e, path=str(path)) from e
    if isinstance(data, dict):
        data["_dir"] = str(path.parent)          # where its sprite files are; never saved
    return parse(data, path.name)


def parse(data: Any, name: str = "map") -> dict[str, Any]:
    """Check map data (from a file or built in code) and fill in defaults."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise CorruptSaveError(f"{name} isn't a hearthglyph map", hint=f'it needs "format": "{FORMAT}"')
    if not isinstance(data.get("version"), int) or data["version"] > VERSION:
        raise SaveVersionError(f"{name} is from a newer version (map format {data.get('version')})")
    data = {"kind": "dungeon", "dark": False, "tier": "deep1", "things": [], **data}
    errors = [p[7:] for p in check(data) if p.startswith("error:")]
    if errors:
        raise HearthErrorGroup(f"{name} has {len(errors)} problem{'s' * (len(errors) > 1)}",
                               [ValidationError(e) for e in errors])
    return data


def check(data: dict[str, Any]) -> list[str]:
    """Problems with map data, each starting ``"error: "`` (can't load) or ``"warning: "`` (can load).

    Warnings cover things that work but are probably mistakes: a chest nobody can reach, a map
    with no way back up.
    """
    out: list[str] = []

    def err(msg: str) -> None:
        out.append("error: " + msg)

    def warn(msg: str) -> None:
        out.append("warning: " + msg)
    for k in ("key", "name"):
        if not isinstance(data.get(k), str) or not data.get(k):
            err(f'"{k}" must be a non-empty string')
    if data.get("kind", "dungeon") not in KINDS:
        err(f'"kind" must be one of {", ".join(KINDS)}')
    from .bestiary import ENCOUNTERS
    if data.get("tier", "deep1") not in TIERS and data.get("tier") not in ENCOUNTERS:
        err(f'"tier" must be one of {", ".join(TIERS)} (or one of the adventure\'s "encounters")')
    legend = data.get("legend")
    rows = data.get("rows")
    custom = data.get("tiles") or {}
    if not isinstance(custom, dict):
        err('"tiles" must map names to tiles')
        custom = {}
    for name, problem in _tile_problems(custom, data.get("sprites") or {}, data.get("_dir")):
        err(f"tile {name!r}: {problem}")
    if not isinstance(legend, dict) or not legend:
        err('"legend" must map characters to tile names')
        return out
    for ch, key in legend.items():
        if len(ch) != 1:
            err(f"legend key {ch!r} must be a single character")
        if key not in TILES and key not in custom:
            err(f"legend {ch!r} names an unknown tile {key!r}")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, str) for r in rows):
        err('"rows" must be a non-empty list of strings')
        return out
    width = len(rows[0])
    if width == 0 or any(len(r) != width for r in rows):
        err("every row must be the same, non-zero length")
        return out
    if width > 400 or len(rows) > 200:
        err("maps can be at most 400×200")
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            if ch not in legend:
                err(f"row {y + 1}, column {x + 1}: {ch!r} isn't in the legend")
                break
    if any(o.startswith("error:") for o in out):
        return out

    def tile(x: int, y: int) -> str:
        return legend[rows[y][x]]

    def walkable(key: str) -> bool:
        if key in custom and isinstance(custom[key], dict):
            return bool(custom[key].get("walkable", True))
        return TILES[key].walkable

    def on_map(t: dict, what: str) -> bool:
        x, y = t.get("x"), t.get("y")
        if not isinstance(x, int) or not isinstance(y, int) or not (0 <= x < width and 0 <= y < len(rows)):
            err(f"{what} at {x},{y} is off the map")
            return False
        return True

    start = data.get("start")
    if not (isinstance(start, list) and len(start) == 2 and all(isinstance(v, int) for v in start)):
        err('"start" must be [x, y]')
        return out
    sx, sy = start
    if not (0 <= sx < width and 0 <= sy < len(rows)):
        err("the start is off the map")
        return out
    if not walkable(tile(sx, sy)):
        err(f"the start ({sx}, {sy}) is on {tile(sx, sy)}, which can't be walked on")
        return out
    reach = _reach(rows, legend, (sx, sy), walkable)
    dialogues = data.get("dialogues") or {}
    if not isinstance(dialogues, dict):
        err('"dialogues" must map names to conversations')
        dialogues = {}
    for name, tree in dialogues.items():
        out += [f"{p.split(': ', 1)[0]}: conversation {name!r}: {p.split(': ', 1)[1]}" for p in _check_talk(tree)]
    if data.get("events") is not None and isinstance(data.get("rows"), list) and data["rows"]:
        from .events import check_events
        out += check_events(data["events"], data)
    sprites = data.get("sprites") or {}
    if not isinstance(sprites, dict):
        err('"sprites" must map names to sprite files or sprite data')
        sprites = {}
    for name, problem in _sprite_problems(sprites, data.get("_dir")):
        err(f"sprite {name!r}: {problem}")
    occupied: dict[tuple[int, int], str] = {}
    for i, t in enumerate(data.get("things", [])):
        if not isinstance(t, dict) or t.get("type") not in THING_TYPES:
            err(f"thing {i + 1} needs a type: one of {', '.join(THING_TYPES)}")
            continue
        what = t["type"]
        if not on_map(t, what):
            continue
        pos = (t["x"], t["y"])
        if what != "sign":
            if pos in occupied:
                warn(f"{what} at {pos[0]},{pos[1]} is on top of a {occupied[pos]}")
            occupied[pos] = what
            if not walkable(tile(*pos)):
                err(f"{what} at {pos[0]},{pos[1]} is inside {tile(*pos)}")
            elif pos not in reach:
                warn(f"{what} at {pos[0]},{pos[1]} can't be reached from the start")
        if what == "chest" and t.get("item") not in ITEMS:
            err(f"chest at {pos[0]},{pos[1]} holds an unknown item {t.get('item')!r}")
        if what in ("monster", "elite") and t.get("look", "slime") not in LOOKS:
            err(f"{what} at {pos[0]},{pos[1]} has an unknown look {t.get('look')!r}")
        if what == "monster" and t.get("encounter") is not None:
            from .bestiary import BESTIARY
            enc = t["encounter"]
            if not isinstance(enc, list) or not enc or any(k not in BESTIARY for k in enc):
                err(f"monster at {pos[0]},{pos[1]}: its encounter is a list of monster keys")
        if what == "elite":
            from .bestiary import BESTIARY
            enc = t.get("encounter")
            if not isinstance(enc, list) or not enc or any(k not in BESTIARY for k in enc):
                err(f"elite at {pos[0]},{pos[1]} needs an encounter: a list of monster keys")
            if not t.get("name"):
                err(f"elite at {pos[0]},{pos[1]} needs a name")
        if what == "npc" and not t.get("name"):
            err(f"npc at {pos[0]},{pos[1]} needs a name")
        if what == "npc" and t.get("look") is not None:
            from .mapart import PEOPLE
            if t["look"] not in PEOPLE:
                err(f"npc at {pos[0]},{pos[1]} has an unknown look {t['look']!r} (one of {', '.join(PEOPLE)})")
        if what == "npc":
            from .quests import QUESTS
            from .shops import SHOPS
            where = f"npc at {pos[0]},{pos[1]}"
            talk = t.get("dialogue")
            if isinstance(talk, str):
                if talk not in dialogues:
                    err(f"{where} has the conversation {talk!r}, which isn't in \"dialogues\"")
            elif talk is not None:
                out += [f"{p.split(': ', 1)[0]}: {where}'s conversation: {p.split(': ', 1)[1]}"
                        for p in _check_talk(talk)]
            if t.get("shop") is not None and t["shop"] not in SHOPS:
                err(f"{where} has an unknown shop {t['shop']!r} (one of {', '.join(SHOPS)})")
            if t.get("quest") is not None and t["quest"] not in QUESTS:
                err(f"{where} gives an unknown quest {t['quest']!r}")
            if t.get("gift") is not None and t["gift"] not in ITEMS:
                err(f"{where} gives an unknown item {t['gift']!r}")
            inn = t.get("inn")
            if inn is not None and (isinstance(inn, bool) or not isinstance(inn, int) or inn < 0):
                err(f"{where} has an inn price that isn't a whole number of 0 or more: {inn!r}")
        if what == "sign" and tile(*pos) != "sign":
            warn(f"sign text at {pos[0]},{pos[1]} isn't on a sign tile")
        if what == "prop" and not t.get("sprite"):
            err(f"prop at {pos[0]},{pos[1]} needs a sprite")
        if t.get("light") is not None and what != "sign":
            _check_light(t["light"], f"{what} at {pos[0]},{pos[1]}", err)
        if t.get("sprite") is not None and what in ("monster", "elite", "npc", "prop") and t["sprite"] not in sprites:
            err(f"{what} at {pos[0]},{pos[1]} uses a sprite {t['sprite']!r} the map doesn't list in \"sprites\"")
    if data.get("kind", "dungeon") == "dungeon" and tile(sx, sy) not in ("stairs_up", "cave", "stairs_down"):
        warn("dungeons usually start on stairs_up, the way back out")
    return out


def _reach(rows: list[str], legend: dict[str, str], start: tuple[int, int],
           walkable=None) -> set[tuple[int, int]]:
    """Cells reachable from ``start``, counting doors and locks as passable (keys open them)."""
    from collections import deque
    w, h = len(rows[0]), len(rows)

    def ok(x: int, y: int) -> bool:
        key = legend[rows[y][x]]
        if key not in TILES:
            return bool(walkable and walkable(key))
        t = TILES[key]
        return t.walkable or bool(t.tags & {"locked", "door", "bombable"})
    seen = {start}
    q = deque([start])
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen and ok(nx, ny):
                seen.add((nx, ny))
                q.append((nx, ny))
    return seen


def _sprite_problems(sprites: dict, folder: "str | None") -> list[tuple[str, str]]:
    import re as _re
    from .spriteedit import check_sprite
    out = []
    for name, src in sprites.items():
        if not isinstance(name, str) or not _re.fullmatch(r"[a-z][a-z0-9_]*", name):
            out.append((str(name), "names are lower-case letters, digits and _"))
        elif isinstance(src, dict):
            out += [(name, p) for p in check_sprite({"key": "sprite", **src})]
        elif not isinstance(src, str) or not src:
            out.append((name, "should be a sprite file's path, or the sprite itself"))
        elif folder is not None:
            try:
                load_sprite_for({"_dir": folder}, src)
            except HearthErrorGroup as e:
                out += [(name, f"{src}: {x.message}") for x in e.leaves()]
            except HearthglyphException as e:
                out.append((name, e.message))
    return out


def _check_talk(tree: Any) -> list[str]:
    from .bestiary import BESTIARY
    from .dialogue import check_dialogue
    from .quests import QUESTS
    from .shops import SHOPS
    return check_dialogue(tree, set(ITEMS), set(QUESTS), set(SHOPS), set(BESTIARY))


TILE_FIELDS = {"sprite", "name", "walkable", "see_through", "joins", "ground", "glyph", "color"}


def _tile_problems(tiles: dict, sprites: dict, folder: "str | None") -> list[tuple[str, str]]:
    import re as _re
    out: list[tuple[str, str]] = []
    for name, spec in tiles.items():
        if not isinstance(name, str) or not _re.fullmatch(r"[a-z][a-z0-9_]*", name):
            out.append((str(name), "names are lower-case letters, digits and _"))
            continue
        if name in TILES:
            out.append((name, "is one of the game's own tiles: give yours another name"))
            continue
        if not isinstance(spec, dict):
            out.append((name, "should say what the tile is: {\"sprite\": ...}"))
            continue
        for k in sorted(set(spec) - TILE_FIELDS):
            out.append((name, f"unknown field {k!r} (one of {', '.join(sorted(TILE_FIELDS))})"))
        for k in ("walkable", "see_through", "joins"):
            if k in spec and not isinstance(spec[k], bool):
                out.append((name, f'"{k}" must be true or false'))
        if "name" in spec and (not isinstance(spec["name"], str) or not spec["name"]):
            out.append((name, '"name" must be some text'))
        if "glyph" in spec and (not isinstance(spec["glyph"], str) or len(spec["glyph"]) != 1):
            out.append((name, '"glyph" must be one character'))
        if "color" in spec and not (isinstance(spec["color"], str) and _re.fullmatch(r"#[0-9a-fA-F]{6}", spec["color"])):
            out.append((name, '"color" must be like "#6a8a4a"'))
        if "ground" in spec and (spec["ground"] not in TILES or spec["ground"] in tiles):
            out.append((name, f"\"ground\" must be one of the game's tiles, not {spec['ground']!r}"))
        src = spec.get("sprite")
        if src is None:
            out.append((name, 'needs a "sprite" to draw it with'))
        elif isinstance(src, str) and src in sprites:
            pass
        elif isinstance(src, dict):
            from .spriteedit import check_sprite
            out += [(name, p) for p in check_sprite({"key": "tile", **src})]
        elif not isinstance(src, str) or not src:
            out.append((name, '"sprite" is a name in "sprites", a sprite file, or the sprite itself'))
        elif folder is not None:
            try:
                load_sprite_for({"_dir": folder}, src)
            except HearthErrorGroup as e:
                out += [(name, f"{src}: {x.message}") for x in e.leaves()]
            except HearthglyphException as e:
                out.append((name, e.message))
    return out


def tile_key(map_key: str, name: str) -> str:
    """The key a map's own tile is added to the game's tiles under (``tile_vault_moss``)."""
    return "tile_" + sprite_key(map_key, name)[4:]


def tile_sprite(data: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """The sprite a map's tile is drawn with."""
    src = spec["sprite"]
    if isinstance(src, str) and src in (data.get("sprites") or {}):
        src = data["sprites"][src]
    return load_sprite_for(data, src)


def register_map_tiles(data: dict[str, Any]) -> dict[str, str]:
    """Add a map's own tiles to the game's tiles and art; returns name → tile key."""
    from collections import Counter
    from . import mapart
    from .tiles import tile as make_tile
    keys = {}
    for name, spec in (data.get("tiles") or {}).items():
        sprite = tile_sprite(data, spec)
        key = tile_key(data["key"], name)
        walk = bool(spec.get("walkable", True))
        common = Counter(ch for r in sprite["frames"][0] for ch in r if ch not in ". ").most_common(1)
        color = spec.get("color") or (sprite["palette"][common[0][0]] if common else "#8a8178")
        make_tile(key, spec.get("name") or name.replace("_", " ").capitalize(), spec.get("glyph") or
                  ("░" if walk else "▓"), color, walkable=walk, transparent=bool(spec.get("see_through", walk)),
                  tags=("custom",))
        mapart.register_tile(key, sprite, spec.get("ground", "floor"), bool(spec.get("joins", False)))
        keys[name] = key
    return keys


def load_sprite_for(data: dict[str, Any], src: "str | dict") -> dict[str, Any]:
    """A map's sprite: inline data, or a sprite file found from the map file's folder."""
    from .spriteedit import FORMAT as SPRITE_FORMAT, VERSION as SPRITE_VERSION, load_sprite, parse_sprite
    if isinstance(src, dict):
        return parse_sprite({"format": SPRITE_FORMAT, "version": SPRITE_VERSION, "key": "sprite", **src})
    path = Path(src)
    if not path.is_absolute():
        path = Path(data.get("_dir") or ".") / path
    return load_sprite(path)


def sprite_key(map_key: str, name: str) -> str:
    """The key a map's sprite is added to the game's art under (``map_vault_lamp``)."""
    import re as _re
    return "map_" + _re.sub(r"[^a-z0-9_]+", "_", f"{map_key}_{name}".lower()).strip("_")


def register_map_sprites(data: dict[str, Any]) -> dict[str, str]:
    """Add a map's sprites to the game's art; returns name → art key."""
    from .spriteedit import register_sprite
    keys = {}
    for name, src in (data.get("sprites") or {}).items():
        sprite = load_sprite_for(data, src)
        keys[name] = register_sprite({**sprite, "key": sprite_key(data["key"], name)})
    return keys


def map_to_area(data: dict[str, Any]) -> tuple[Area, Vec]:
    """Build an :class:`Area` (and its start) from checked map data."""
    rows, legend = data["rows"], data["legend"]
    tkeys = register_map_tiles(data)
    m = TileMap(len(rows[0]), len(rows), "floor")
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            m.tiles[y * m.width + x] = tkeys.get(legend[ch], legend[ch])
    area = Area(data["key"], data["name"], m, kind=data.get("kind", "dungeon"), dark=bool(data.get("dark")),
                tier=data.get("tier", "deep1"))
    area.sprites = dict(data.get("sprites") or {})
    area.dialogues = dict(data.get("dialogues") or {})
    area.events = list(data.get("events") or [])
    area.tiles = dict(data.get("tiles") or {})
    area.tile_names = {k: name for name, k in tkeys.items()}
    keys = register_map_sprites(data)

    def custom(t: dict, e: Entity) -> Entity:
        if t.get("light"):
            e.data["light"] = light_spec(t["light"])
        if t.get("sprite"):
            e.data["sprite"], e.data["sprite_name"] = keys[t["sprite"]], t["sprite"]
            if e.hostile:
                e.data["battle_sprite"] = keys[t["sprite"]]       # it leads the fight looking like this
        return e
    for i, t in enumerate(data.get("things", [])):
        p = Vec(t["x"], t["y"])
        kind = t["type"]
        if kind == "chest":
            area.entities.append(custom(t, chest(p, t["item"], int(t.get("n", 1)), t.get("name", "Chest"))))
        elif kind == "monster":
            name, glyph, color = LOOKS[t.get("look", "slime")]
            moves = t.get("moves", "chase")
            brain = Wander() if moves == "wander" else Chase(sight=int(t.get("sight", 7)), fakeout=0.25,
                                                             interval=0.38 + (i * 37 % 23) / 100)
            mdata: dict[str, Any] = {"sprite": t.get("look", "slime"), "look": t.get("look", "slime")}
            if t.get("encounter"):
                mdata["encounter"] = list(t["encounter"])        # its own fight, not one from the tier
            from .bestiary import BESTIARY as _B
            if mdata["look"] in _B and _B[mdata["look"]].sprite:
                mdata["sprite"] = _B[mdata["look"]].sprite        # an adventure's monster drawn its own way
            area.entities.append(custom(t, Entity(t.get("name", name), t.get("glyph", glyph), t.get("color", color),
                                                   p, "monster", brain=brain, tier=t.get("tier", area.tier),
                                                   data=mdata)))
        elif kind == "elite":
            name, glyph, color = LOOKS[t.get("look", "wraith")]
            e = elite(p, t["name"], t.get("glyph", glyph), t.get("color", color), list(t["encounter"]),
                      t.get("tier", area.tier), float(t.get("scale", 1.0)), int(t.get("sight", 3)))
            e.data["sprite"] = e.data["look"] = t.get("look", "wraith")
            area.entities.append(custom(t, e))
        elif kind == "npc":
            person = npc(p, t["name"], list(t.get("lines") or []), t.get("glyph", "☺"),
                         t.get("color", "#ffd27a"), t.get("gift"), t.get("quest"), t.get("portrait"),
                         shop=t.get("shop"), inn=t.get("inn"))
            if t.get("look"):
                person.data["look"] = t["look"]
            talk = t.get("dialogue")
            if isinstance(talk, str):
                person.data["dialogue_ref"] = talk
                talk = (data.get("dialogues") or {}).get(talk)
            if talk:
                person.data["dialogue"] = talk
            area.entities.append(custom(t, person))
        elif kind == "sign":
            area.signs[p] = str(t.get("text", ""))
        elif kind == "prop":
            area.entities.append(custom(t, Entity(
                t.get("name", t["sprite"].replace("_", " ").capitalize()), t.get("glyph", "◆"),
                t.get("color", "#c8a060"), p, "prop", blocks=bool(t.get("solid", True)),
                data={"text": t.get("text", "")})))
    for y in range(m.height):
        for x in range(m.width):
            if m.key(x, y) == "campfire":
                area.safe.append(Vec(x, y))
    return area, Vec(*data["start"])


# ===================================================================== built in
def builtin_path(name: str) -> Path:
    """The path of a map that ships with hearthglyph (``"vault"``)."""
    return Path(str(resources.files("hearthglyph.realm") / "maps" / f"{name}.json"))


def builtin(name: str) -> dict[str, Any]:
    """Load a map that ships with hearthglyph."""
    return load_map(builtin_path(name))


__all__ = ["load_map", "save_map", "parse", "check", "map_to_area", "area_to_map", "entity_to_thing", "dumps",
           "builtin", "builtin_path", "legend_for", "LOOKS", "TIERS", "THING_TYPES", "DEFAULT_CHARS", "FORMAT",
           "load_sprite_for", "register_map_sprites", "sprite_key", "register_map_tiles", "tile_key", "tile_sprite",
           "TILE_FIELDS"]
