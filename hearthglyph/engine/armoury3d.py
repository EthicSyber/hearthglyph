"""Weapons and enemies as a file, for 3D levels: an ``armoury.json`` beside a level adds to those
that come with hearthglyph, or changes them, and the level can then use them by name::

    from dataclasses import replace
    from hearthglyph.engine.armoury3d import Armoury3D
    from hearthglyph.engine.shoot3d import FOES, WEAPONS

    axe = replace(WEAPONS["sword"], name="axe", damage=60, every=0.9)
    brute = replace(FOES["skeleton"], name="brute", hp=150, scale=1.3)
    Armoury3D([axe], [brute]).save("levels/armoury.json")

The file says only what's different from a plain :class:`~hearthglyph.engine.shoot3d.Weapon3D` or
:class:`~hearthglyph.engine.shoot3d.FoeKind3D`. A ``model`` is a sample's or a kit's name, or an OBJ
file in the same folder or one inside it. ``hearthglyph armouryedit`` edits the file.

:func:`takes`, :func:`per_second` and :func:`lasts` are the sums for a fair fight.
"""
from __future__ import annotations

import json
import math
from dataclasses import MISSING, fields, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from ..errors import CorruptSaveError, HearthValueError, StorageError
from ..term.color import Color
from .kit3d import KITS
from .level3d import ARMOURY, SUPPLIES, own_file
from .model3d import SAMPLES
from .shoot3d import FOES, THROWN, WEAPONS, Battle3D, FoeKind3D, Weapon3D

STOCK = {**WEAPONS, **THROWN}
"""Every weapon that comes with hearthglyph, those only enemies use among them."""


class Armoury3D:
    """Weapons and enemies of your own.

    :param weapons: :class:`~hearthglyph.engine.shoot3d.Weapon3D`\\ s, each under its own name; one
        named like one of hearthglyph's takes its place
    :param foes: the same for :class:`~hearthglyph.engine.shoot3d.FoeKind3D`. What one throws joins
        the weapons
    :param folder: where their model files are
    """

    def __init__(self, weapons: Iterable[Weapon3D] = (), foes: Iterable[FoeKind3D] = (), folder: Any = "."):
        self.folder = Path(folder)
        self.weapons: dict[str, Weapon3D] = {}
        """Your own weapons, by name."""
        self.foes: dict[str, FoeKind3D] = {}
        """Your own enemies, by name."""
        for thing, there in [(w, self.weapons) for w in weapons] + [(k, self.foes) for k in foes]:
            _named(thing.name)
            if thing.name in there:
                raise HearthValueError(f"there are two called {thing.name}")
            if thing.model or there is self.foes:
                _model_name(thing.model, thing.name)
            there[thing.name] = thing                                                      # type: ignore[index]
        for k in self.foes.values():
            if k.summons and k.summons not in self.foes and k.summons not in FOES:
                raise HearthValueError(f"{k.name} summons {k.summons!r}, and there's no enemy called that")
            t = k.throws
            if t is not None and t != STOCK.get(t.name) and self.weapons.setdefault(t.name, t) != t:
                raise HearthValueError(f"{k.name} throws a {t.name} that isn't the {t.name} here")

    def __repr__(self) -> str:
        return f"<Armoury3D: {len(self.weapons)} weapons, {len(self.foes)} enemies>"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Armoury3D) and (self.weapons, self.foes) == (other.weapons, other.foes)

    __hash__ = None                                                                        # type: ignore[assignment]

    def _found(self, thing: Any) -> Any:
        return replace(thing, model=str(self.folder / thing.model)) if thing.model.lower().endswith(".obj") else thing

    @property
    def arms(self) -> dict[str, Weapon3D]:
        """Every weapon there is, hearthglyph's and yours, ready to use."""
        return {**STOCK, **{n: self._found(w) for n, w in self.weapons.items()}}

    @property
    def kinds(self) -> dict[str, FoeKind3D]:
        """Every enemy there is, ready to use."""
        arms = self.arms
        return {n: replace(k, throws=arms[k.throws.name]) if k.throws is not None else k
                for n, k in {**FOES, **{n: self._found(k) for n, k in self.foes.items()}}.items()}

    # ---------------------------------------------------------------- the file
    def to_data(self) -> dict[str, Any]:
        """Your own weapons and enemies as plain data."""
        return {"format": 1, "weapons": [to_record(w) for w in self.weapons.values()], "foes": [to_record(k) for k in self.foes.values()]}

    @classmethod
    def from_data(cls, data: Any, folder: Any = ".") -> "Armoury3D":
        """Read one from plain data (:class:`CorruptSaveError` if it doesn't make sense)."""
        if not isinstance(data, dict) or data.get("format") != 1:
            raise CorruptSaveError("this isn't an armoury")
        rows = {k: data.get(k, []) for k in ("weapons", "foes")}
        if not all(isinstance(r, list) and all(isinstance(i, dict) for i in r) for r in rows.values()):
            raise CorruptSaveError("an armoury has a list of weapons and a list of foes")
        try:
            weapons = [_read(Weapon3D, r) for r in rows["weapons"]]
            arms = {**STOCK, **{w.name: w for w in weapons}}
            return cls(weapons, [_read(FoeKind3D, r, arms) for r in rows["foes"]], folder)
        except HearthValueError as e:
            raise CorruptSaveError(f"this armoury doesn't make sense: {e}", cause=e) from e

    def save(self, path: Any) -> Path:
        """Write its file, one to a line. Models are looked for beside it from now on."""
        from ..term.store import atomic_write
        d = self.to_data()
        parts = [f'  "{k}": [' + ",".join("\n    " + json.dumps(r, ensure_ascii=False) for r in d[k]) + ("\n  ]" if d[k] else "]")
                 for k in ("weapons", "foes")]
        self.folder = Path(path).parent
        return atomic_write(path, '{\n  "format": 1,\n' + ",\n".join(parts) + "\n}\n")

    @classmethod
    def load(cls, path: Any) -> "Armoury3D":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't an armoury"""
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't an armoury", cause=e, path=str(path)) from e
        try:
            return cls.from_data(data, path.parent)
        except CorruptSaveError as e:
            raise CorruptSaveError(f"{path.name}: {e.message}", cause=e, path=str(path)) from e


def armoury_beside(folder: Any) -> Armoury3D:
    """The armoury in a folder, read again if it has changed; one with nothing of its own in it if
    there's no file."""
    path = Path(folder) / ARMOURY
    try:
        stat = path.stat()
    except OSError:
        return Armoury3D(folder=folder)
    return _load(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=16)
def _load(path: str, stamp: int, size: int) -> Armoury3D:
    return Armoury3D.load(path)


def _named(name: Any) -> None:
    if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > 24:
        raise HearthValueError(f"a name is 1 to 24 letters, not {name!r}")
    if name in SUPPLIES:
        raise HearthValueError(f"{name} is something to pick up already")


def _model_name(model: str, whose: str) -> None:
    if model not in KITS and model not in SAMPLES and not own_file(model):
        raise HearthValueError(f"{whose} has no model called {model!r}",
                               hint=f"{', '.join((*SAMPLES, *KITS))}, or an .obj file in the same folder or one inside it")


def to_record(thing: Weapon3D | FoeKind3D) -> dict[str, Any]:
    """A weapon or an enemy as plain data: its name, and whatever isn't as it would be anyway."""
    out: dict[str, Any] = {"name": thing.name}
    for f in fields(thing):
        v = getattr(thing, f.name)
        if f.name != "name" and v != f.default:
            out[f.name] = v.name if isinstance(v, Weapon3D) else dict(v) if f.name == "takes" else list(v) if isinstance(v, tuple) else v
    return out


def _read(cls: type, record: dict[str, Any], arms: dict[str, Weapon3D] | None = None) -> Any:
    """A weapon or an enemy from its data, checked."""
    whose = record.get("name")
    _named(whose)
    known = {f.name: f.default for f in fields(cls)}
    says: dict[str, Any] = {}
    for k, v in record.items():
        if k not in known:
            raise HearthValueError(f"{whose} says {k!r}, which means nothing here", hint=", ".join(known))
        usual = known[k]
        if k == "throws":
            if v is None:
                continue
            if not isinstance(v, str) or v not in (arms or {}):
                raise HearthValueError(f"{whose} throws {v!r}, and there's no weapon called that")
            v = arms[v]                                                                    # type: ignore[index]
        elif k == "takes":
            if not isinstance(v, dict) or not all(isinstance(n, str) and _number(x) for n, x in v.items()):
                raise HearthValueError(f"{whose} takes a share of each kind of damage, such as {{\"pierce\": 0.2}}")
            v = tuple(sorted((n, float(x)) for n, x in v.items()))
        elif k == "summon_at":
            if not isinstance(v, (list, tuple)) or not all(_number(n) for n in v):
                raise HearthValueError(f"{whose}'s summon_at is a list of shares of its health, such as [0.66, 0.33]")
            v = tuple(float(n) for n in v)
        elif k == "held":
            if not isinstance(v, (list, tuple)) or len(v) != 4 or not all(_number(n) for n in v):
                raise HearthValueError(f"{whose}'s held is four numbers: right, up, ahead and its size")
            v = tuple(float(n) for n in v)
        elif usual is MISSING or isinstance(usual, str):
            if not isinstance(v, str):
                raise HearthValueError(f"{whose}'s {k} is text, not {v!r}")
            if k == "color":
                Color.parse(v)
        elif not _number(v):
            raise HearthValueError(f"{whose}'s {k} is a number, not {v!r}")
        elif isinstance(usual, int):
            v = int(v)
        elif v < 0:
            raise HearthValueError(f"{whose}'s {k} can't be less than nothing")
        says[k] = v
    return cls(**says)


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# ------------------------------------------------------------------------------- the sums
def hits(weapon: Weapon3D, foe: FoeKind3D) -> float:
    """How many attacks it takes to beat an enemy if they all land."""
    each = weapon.damage * weapon.shots * foe.taken(weapon.kind)
    return math.ceil(foe.hp / each - 1e-9) if each > 0 else math.inf


def _rounds(w: Weapon3D) -> float:
    return max(1, w.clip // max(1, w.uses)) if w.clip else math.inf


def takes(weapon: Weapon3D, foe: FoeKind3D) -> float:
    """How many seconds that is, from the first attack to the last, reloading and all."""
    n = hits(weapon, foe)
    if n == math.inf:
        return n
    return (n - 1) * weapon.every + ((n - 1) // _rounds(weapon)) * weapon.reload


def per_second(weapon: Weapon3D) -> float:
    """The damage it does a second in a long fight, reloading and all."""
    each, n = weapon.damage * weapon.shots, _rounds(weapon)
    return each / weapon.every if n == math.inf else each * n / (n * weapon.every + weapon.reload)


def lasts(foe: FoeKind3D, health: float = Battle3D.most_health, throwing: bool = False) -> tuple[float, float]:
    """How many of an enemy's attacks you can take, and for about how many seconds if you stand
    still; ``throwing`` for what it throws."""
    each = foe.damage if not throwing else foe.throws.damage * foe.throws.shots if foe.throws is not None else 0.0
    if each <= 0:
        return math.inf, math.inf
    n = math.ceil(health / each - 1e-9)
    return n, foe.windup + (n - 1) * max(foe.every, foe.windup + 0.3)


__all__ = ["Armoury3D", "STOCK", "armoury_beside", "to_record", "hits", "takes", "per_second", "lasts"]
