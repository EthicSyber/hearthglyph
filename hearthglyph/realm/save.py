"""Saving and loading Ashen Deep, on top of :mod:`hearthglyph.term.store`.

The world is generated from a seed, so a save holds only what play has changed: the party,
quests, where you are, and for each area the tiles that differ from a fresh world (opened doors,
broken seals), what has been explored, and which creatures and chests remain and where.

    from hearthglyph.realm.save import save_game, load_game, saves

    save_game(adv, "slot1")
    adv = load_game("slot1")
    for info in saves().list():
        print(info.name, info.meta["area"], info.when)

A save that can't be understood raises :class:`~hearthglyph.errors.CorruptSaveError`; one from a
newer version raises :class:`~hearthglyph.errors.SaveVersionError`. Parts that no longer fit the
world (an area that's gone, a creature that's moved out of a wall) are dropped or put back
somewhere safe instead of failing the whole load.
"""
from __future__ import annotations

import random
from collections import Counter
from functools import lru_cache
from typing import Any

from ..errors import CorruptSaveError, HearthglyphException
from ..term.store import Settings, Store, data_dir, pack_bytes, unpack_bytes
from .geometry import Vec
from .quests import QUESTS
from .rpg import ITEMS, JOBS, Combatant, make_hero
from .world import World, ashen_deep

APP = "hearthglyph"
KIND = "ashen-deep"
VERSION = 2
SLOTS = ("slot1", "slot2", "slot3")
AUTOSAVE = "autosave"

HERO_FIELDS = ("name", "level", "max_hp", "hp", "max_mp", "mp", "atk", "defense", "mag", "res", "spd", "luck",
               "affinities", "statuses", "abilities", "job", "exp", "equipment", "row")

DEFAULT_SETTINGS = {"pixel_map": True, "autosave": True, "map_zoom": 0,    # map_zoom 0: fit the window
                    "battle_mode": "wait", "battle_speed": "normal"}
#: How fast battles go, by the name in the settings.
BATTLE_SPEEDS = {"slow": 0.6, "normal": 1.0, "fast": 1.5, "fastest": 2.2}


def saves(folder=None) -> Store:
    """The store that holds Ashen Deep saves (``folder`` overrides where, e.g. in tests)."""
    return Store(APP, version=VERSION, migrations=MIGRATIONS, kind=KIND,
                 folder=folder if folder is not None else data_dir(APP) / "ashen-deep" / "saves")


def saves_for(source=None) -> Store:
    """The store for an adventure folder's saves (each adventure keeps its own), or Ashen Deep's."""
    if not source:
        return saves()
    from .adventure import slug
    return Store(APP, version=VERSION, migrations=MIGRATIONS, kind=KIND,
                 folder=data_dir(APP) / "adventures" / slug(source) / "saves")


def settings(folder=None) -> Settings:
    """Ashen Deep's settings (pixel map, autosave)."""
    store = Store(APP, kind=f"{KIND}-settings",
                  folder=folder if folder is not None else data_dir(APP) / "ashen-deep")
    return Settings(store, DEFAULT_SETTINGS)


def _money_1_to_2(data: Any) -> Any:
    """Version 2 calls the party's money ``money`` (it was ``gold``)."""
    if isinstance(data, dict) and isinstance(data.get("party"), dict):
        party = dict(data["party"])
        if "gold" in party:
            party.setdefault("money", party.pop("gold"))
        data = {**data, "party": party}
    return data


# Format migrations, one per version: each turns a save of that version into the next.
MIGRATIONS: dict = {1: _money_1_to_2}


@lru_cache(maxsize=4)
def _pristine(seed: int, source: str | None = None) -> dict[str, tuple[tuple[str, ...], tuple[str, ...]]]:
    """Each area's tiles and entity names in a fresh world for ``seed`` (or the adventure at ``source``)."""
    if source:
        from .adventure import build_world, load_adventure
        w = build_world(load_adventure(source))
    else:
        w = ashen_deep(seed)
    return {k: (tuple(a.map.tiles), tuple(e.name for e in a.entities)) for k, a in w.areas.items()}


# ===================================================================== write
def snapshot(adv) -> dict[str, Any]:
    """Everything needed to rebuild ``adv`` (an :class:`~hearthglyph.realm.ui.Adventure`), as JSON data."""
    fresh = _pristine(adv.seed, adv.source)
    areas = {}
    for key, area in adv.world.areas.items():
        base_tiles, base_names = fresh.get(key, ((), ()))
        m = area.map
        changed = [[i, t] for i, t in enumerate(m.tiles) if i >= len(base_tiles) or base_tiles[i] != t]
        ents = []
        index = {id(e): i for i, e in enumerate(_originals(adv, key))}
        for e in area.entities:
            i = index.get(id(e))
            if i is None:
                continue
            ents.append({"i": i, "name": e.name, "pos": [e.pos.x, e.pos.y], "data": _plain(e.data)})
        entry: dict[str, Any] = {"entities": ents}
        if changed:
            entry["tiles"] = changed
        if any(m.explored):
            entry["explored"] = pack_bytes(m.explored)
        areas[key] = entry
    p = adv.party
    rng_version, rng_state, gauss = adv.rng.getstate()
    out = {
        "seed": adv.seed,
        "area": adv.area_key,
        "pos": [adv.pos.x, adv.pos.y],
        "respawn": [adv.respawn[0], adv.respawn[1].x, adv.respawn[1].y] if adv.respawn else None,
        "battles": adv.battles, "steps": adv.steps, "won": adv.won,
        "play_time": round(float(getattr(adv, "play_time", 0.0)), 2),
        "talked": sorted(adv.talked),
        "rng": [rng_version, list(rng_state), gauss],
        "flags": _plain(adv.world.flags),
        "party": {
            "members": [{k: _plain(getattr(m, k)) for k in HERO_FIELDS} for m in p.members],
            "inventory": {k: n for k, n in p.inventory.items() if n > 0},
            "key_items": {k: n for k, n in p.key_items.items() if n > 0},
            "money": p.money,
        },
        "quests": {"state": dict(adv.quests.state), "kills": dict(adv.quests.kills), "slain": sorted(adv.quests.slain)},
        "areas": areas,
    }
    if adv.source:
        out["adventure"] = str(adv.source)          # the folder it's played from
    return out


def _originals(adv, key: str) -> list:
    """The entities an area started with, in their original order (their index is their id)."""
    return adv.original_entities.get(key, [])


def _plain(v: Any) -> Any:
    """``v`` as JSON data (Vec → [x, y], sets and tuples → lists)."""
    if isinstance(v, Vec):
        return [v.x, v.y]
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        items = [_plain(x) for x in v]
        return sorted(items, key=repr) if isinstance(v, (set, frozenset)) else items
    return v


def meta(adv) -> dict[str, Any]:
    """The summary shown in save lists."""
    p = adv.party
    return {
        "area": adv.area.name,
        "levels": [m.level for m in p.members],
        "money": p.money,
        "quests": len(adv.quests.finished()),
        "play_time": round(float(getattr(adv, "play_time", 0.0)), 1),
        "won": adv.won,
        **({"adventure": adv.story["title"]} if adv.story else {}),
    }


def save_game(adv, name: str = AUTOSAVE, store: Store | None = None) -> None:
    """Save an adventure under ``name`` (``"slot1"``…, or ``"autosave"``)."""
    (store or saves_for(adv.source)).save(name, snapshot(adv), meta=meta(adv))


# ====================================================================== read
def restore(data: Any):
    """Rebuild an :class:`~hearthglyph.realm.ui.Adventure` from :func:`snapshot` data.

    :raises CorruptSaveError: if the data isn't a usable save
    """
    from .ui import Adventure
    try:
        return _restore(Adventure, data)
    except HearthglyphException:
        raise
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as e:
        raise CorruptSaveError("the save is missing or has malformed parts", cause=e,
                               hint="load another slot or start a new game") from e


def _restore(Adventure, data: dict):
    if not isinstance(data, dict):
        raise CorruptSaveError("a save must be a dict")
    seed = int(data["seed"])
    source = data.get("adventure")
    adv = Adventure(seed, source=source) if source else Adventure(seed)
    world: World = adv.world

    # party
    pd = data["party"]
    members = []
    for md in pd["members"]:
        job = md.get("job") if md.get("job") in JOBS else "warrior"
        hero: Combatant = make_hero(str(md["name"]), job)
        for k in HERO_FIELDS:
            if k in md and k not in ("job",):
                setattr(hero, k, md[k])
        hero.equipment = {s: k for s, k in dict(hero.equipment).items() if k in ITEMS}
        hero.abilities = [a for a in hero.abilities if isinstance(a, str)] or ["attack"]
        hero.row = hero.row if hero.row in ("front", "back") else "front"
        hero.hp = max(0, min(int(hero.hp), int(hero.max_hp)))
        hero.mp = max(0, min(int(hero.mp), int(hero.max_mp)))
        members.append(hero)
    if not members:
        raise CorruptSaveError("the save has no party")
    adv.party.members = members
    adv.party.inventory = Counter({k: int(n) for k, n in pd.get("inventory", {}).items() if k in ITEMS and n > 0})
    adv.party.key_items = Counter({k: int(n) for k, n in pd.get("key_items", {}).items() if k in ITEMS and n > 0})
    adv.party.money = max(0, int(pd.get("money", 0)))

    # quests
    qd = data.get("quests", {})
    adv.quests.state = {k: str(v) for k, v in qd.get("state", {}).items() if k.split(":")[0] in QUESTS}
    adv.quests.kills = Counter({k: int(n) for k, n in qd.get("kills", {}).items()})
    adv.quests.slain = set(qd.get("slain", []))

    # areas
    fresh = _pristine(seed, source)
    for key, entry in data.get("areas", {}).items():
        area = world.areas.get(key)
        if area is None:
            continue
        m = area.map
        n = len(m.tiles)
        from .tiles import TILES
        for i, t in entry.get("tiles", []):
            if isinstance(i, int) and 0 <= i < n and t in TILES:
                m.tiles[i] = t
        if "explored" in entry:
            mask = unpack_bytes(entry["explored"])
            if len(mask) == n:
                m.explored[:] = mask
        originals = list(area.entities)
        names = fresh.get(key, ((), ()))[1]
        keep = []
        for ed in entry.get("entities", []):
            i = ed.get("i")
            if not isinstance(i, int) or not 0 <= i < len(originals) or names[i] != ed.get("name"):
                continue                       # the world has changed since this save
            e = originals[i]
            x, y = ed.get("pos", [e.pos.x, e.pos.y])
            if m.in_bounds(x, y):
                e.pos = Vec(int(x), int(y))
            if isinstance(ed.get("data"), dict):
                e.data.update(ed["data"])
            keep.append(e)
        area.entities[:] = keep

    # where we are
    ak = data.get("area")
    if ak in world.areas:
        adv.area_key = ak
        x, y = data.get("pos", [world.start_pos.x, world.start_pos.y])
        adv.pos = Vec(int(x), int(y))
        if not adv.area.map.in_bounds(*adv.pos) or not adv.area.map.walkable(*adv.pos):
            adv.area_key, adv.pos = world.start_area, world.start_pos
    r = data.get("respawn")
    if r and r[0] in world.areas and world.areas[r[0]].map.in_bounds(r[1], r[2]):
        adv.respawn = (r[0], Vec(int(r[1]), int(r[2])))
    adv.battles = int(data.get("battles", 0))
    adv.steps = int(data.get("steps", 0))
    adv.won = bool(data.get("won", False))
    adv.play_time = float(data.get("play_time", 0.0))
    adv.talked = set(data.get("talked", []))
    if isinstance(data.get("flags"), dict):
        world.flags.update(data["flags"])
    rs = data.get("rng")
    if rs:
        try:
            adv.rng.setstate((int(rs[0]), tuple(int(v) for v in rs[1]), rs[2]))
        except (TypeError, ValueError):
            adv.rng = random.Random(seed * 31 + adv.steps)
    return adv


def load_game(name: str = AUTOSAVE, store: Store | None = None, source=None):
    """Load an adventure saved with :func:`save_game` (from ``store``, or the store of the
    adventure folder ``source``, or Ashen Deep's)."""
    return restore((store or saves_for(source)).load(name))


def latest(store: Store | None = None, source=None) -> str | None:
    """The name of the most recent usable save, if any."""
    for info in (store or saves_for(source)).list():
        if info.ok or info.version:
            return info.name
    return None


__all__ = ["saves", "saves_for", "settings", "snapshot", "restore", "meta", "save_game", "load_game", "latest", "SLOTS",
           "AUTOSAVE", "VERSION", "DEFAULT_SETTINGS", "BATTLE_SPEEDS"]
