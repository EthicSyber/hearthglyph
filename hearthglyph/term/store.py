"""Saving data safely: app folders, atomic writes, versioned save files and settings.

* :func:`data_dir` and :func:`config_dir` find the right per-user folder on macOS, Linux and
  Windows (``HEARTHGLYPH_DATA_DIR`` overrides both, which is handy in tests).
* :func:`atomic_write` replaces a file in one step, so a crash or a full disk never leaves half a
  file behind.
* :class:`Store` keeps named JSON saves in a folder. Each save records a format version and a
  checksum; older versions are upgraded through your migrations, damaged files fall back to the
  previous good copy, and nothing is ever silently thrown away.
* :class:`Settings` is a small dict of preferences with defaults, saved as you change it.

::

    store = Store("my-game", version=2, migrations={1: add_gold_field})
    store.save("slot1", {"level": 3, "gold": 40}, meta={"title": "Floor 3"})
    data = store.load("slot1")
    for info in store.list():
        print(info.name, info.saved_at, info.meta)

    settings = Settings(Store("my-game"), defaults={"theme": "ember", "speed": 1.0})
    settings["speed"] = 1.5          # saved straight away
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from ..errors import (CorruptSaveError, HearthKeyError, HearthTypeError, HearthValueError, SaveVersionError,
                      StorageError)

ENV_DIR = "HEARTHGLYPH_DATA_DIR"
FORMAT = "hearthglyph-save"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,63}$")


# =================================================================== folders
def _check_app(app: str) -> str:
    if not isinstance(app, str) or not _NAME.match(app) or app in (".", ".."):
        raise HearthValueError(f"{app!r} isn't a usable app name",
                               hint="letters, digits, spaces, '.', '_' or '-', up to 64 characters", value=app)
    return app


def data_dir(app: str, create: bool = True) -> Path:
    """The per-user folder for an app's data (saves, history, caches you want to keep).

    * macOS: ``~/Library/Application Support/<app>``
    * Linux and others: ``$XDG_DATA_HOME/<app>``, or ``~/.local/share/<app>``
    * Windows: ``%APPDATA%\\<app>``

    ``HEARTHGLYPH_DATA_DIR`` (if set) is used instead of the platform folder.
    """
    _check_app(app)
    override = os.environ.get(ENV_DIR)
    if override:
        base = Path(override).expanduser()
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    path = base / app
    if create:
        _mkdir(path)
    return path


def config_dir(app: str, create: bool = True) -> Path:
    """The per-user folder for an app's settings (``$XDG_CONFIG_HOME`` on Linux, the data folder elsewhere)."""
    _check_app(app)
    if os.environ.get(ENV_DIR) or sys.platform in ("darwin", "win32"):
        return data_dir(app, create)
    path = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / app
    if create:
        _mkdir(path)
    return path


def _mkdir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise StorageError(f"couldn't create {path}", cause=e, path=str(path)) from e


# ============================================================== atomic write
def atomic_write(path: "str | os.PathLike[str]", data: "bytes | str", backup: bool = False) -> Path:
    """Write ``data`` to ``path`` so that the file is always either the old version or the new one.

    The data goes to a temporary file in the same folder, is flushed to disk, then renamed over
    the target. With ``backup=True`` the previous file is kept as ``<name>.bak``.

    :raises StorageError: if the folder can't be written (the original file is left untouched)
    """
    path = Path(path)
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if not isinstance(raw, (bytes, bytearray)):
        raise HearthTypeError(f"atomic_write needs bytes or str, not {type(data).__name__}", value=data)
    _mkdir(path.parent)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:                                   # mkstemp makes the file private: give it normal permissions
            os.chmod(tmp, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o666 & ~_umask())
        except OSError:
            pass
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if backup and path.exists():
            _replace(path, path.with_name(path.name + ".bak"))
        _replace(tmp, path)
        tmp = None
        _fsync_dir(path.parent)
    except OSError as e:
        raise StorageError(f"couldn't write {path}", cause=e, path=str(path)) from e
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return path


def _umask() -> int:
    """The process's umask (read without changing it where the platform allows)."""
    try:
        with open("/proc/self/status", encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("Umask:"):
                    return int(line.split()[1], 8)
    except OSError:
        pass
    mask = os.umask(0o022)                     # the only portable way: set it back straight away
    os.umask(mask)
    return mask


#: Windows refuses to replace a file that another program (a virus scanner, a backup tool,
#: the search indexer) has open for a moment; on Windows a refused rename is retried briefly.
RETRY_REPLACE = sys.platform == "win32"


def _replace(src: "str | os.PathLike[str]", dst: "str | os.PathLike[str]") -> None:
    delay = 0.01
    for _ in range(8):                         # about 2.5 seconds in all
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if not RETRY_REPLACE:
                raise
            time.sleep(delay)
            delay *= 2
    os.replace(src, dst)


def _fsync_dir(folder: Path) -> None:
    """Make the rename itself durable (not possible on every platform; best effort)."""
    if sys.platform == "win32":
        return
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


# ===================================================================== store
@dataclass(frozen=True)
class SaveInfo:
    """What :meth:`Store.list` knows about a save without loading all of it."""
    name: str
    path: Path
    version: int
    saved_at: float
    meta: dict = field(default_factory=dict)
    ok: bool = True               # False if the file is damaged (it may still load from its backup)

    @property
    def when(self) -> str:
        """``saved_at`` as local ``YYYY-MM-DD HH:MM``."""
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.saved_at)) if self.saved_at else "?"


Migration = Callable[[Any], Any]


def _checksum(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _jsonable(data: Any) -> str:
    try:
        return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as e:
        raise HearthTypeError("save data must be JSON: dicts, lists, strings, numbers, booleans and None",
                              cause=e, hint="convert sets to lists and objects to dicts first") from e


class Store:
    """Named, versioned JSON saves in a folder.

    :param app: your app's name; saves go in ``data_dir(app)`` (or ``folder``)
    :param version: the current format of your data (a whole number, starting at 1)
    :param migrations: ``{old_version: fn}``; each ``fn`` turns data of that version into the next
    :param folder: use this folder instead of the app's data folder
    :param kind: a label stored in each file so saves from different stores aren't mixed up
    :param backups: keep the previous copy of each save as ``<name>.json.bak`` (used if a save is damaged)
    """

    def __init__(self, app: str, version: int = 1, migrations: Mapping[int, Migration] | None = None,
                 folder: "str | os.PathLike[str] | None" = None, kind: str | None = None, backups: bool = True):
        if not isinstance(version, int) or version < 1:
            raise HearthValueError("version must be a whole number from 1", value=version)
        migrations = dict(migrations or {})
        for v, fn in migrations.items():
            if not isinstance(v, int) or not 1 <= v < version:
                raise HearthValueError(f"migration key {v!r} must be a version below {version}", value=v)
            if not callable(fn):
                raise HearthTypeError(f"migration {v} must be a function", value=fn)
        self.app = _check_app(app)
        self.version = version
        self.migrations = migrations
        self.kind = kind or app
        self.backups = backups
        self._folder = Path(folder).expanduser() if folder is not None else None

    @property
    def folder(self) -> Path:
        """Where the saves live (created on first use)."""
        if self._folder is not None:
            _mkdir(self._folder)
            return self._folder
        return data_dir(self.app)

    def path(self, name: str) -> Path:
        """The file for a save name."""
        if not isinstance(name, str) or not _NAME.match(name):
            raise HearthValueError(f"{name!r} isn't a usable save name",
                                   hint="letters, digits, spaces, '.', '_' or '-', up to 64 characters", value=name)
        return self.folder / f"{name}.json"

    # ----------------------------------------------------------- write
    def save(self, name: str, data: Any, meta: Mapping[str, Any] | None = None) -> Path:
        """Save ``data`` (anything JSON can hold) under ``name``.

        ``meta`` is a small dict shown by :meth:`list` without loading the data, e.g. a title,
        a level or a play time.
        """
        payload = _jsonable(data)
        envelope = {
            "format": FORMAT, "kind": self.kind, "version": self.version, "saved_at": time.time(),
            "meta": json.loads(_jsonable(dict(meta or {}))), "checksum": _checksum(payload),
            "data": json.loads(payload),
        }
        text = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n"
        return atomic_write(self.path(name), text, backup=self.backups)

    # ------------------------------------------------------------ read
    def _read(self, path: Path) -> dict:
        try:
            text = path.read_text("utf-8")
        except FileNotFoundError:
            raise
        except (OSError, UnicodeDecodeError) as e:
            raise CorruptSaveError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        try:
            env = json.loads(text)
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't valid JSON (it may have been cut short)", cause=e,
                                   path=str(path)) from e
        if not isinstance(env, dict) or env.get("format") != FORMAT or "data" not in env:
            raise CorruptSaveError(f"{path.name} isn't a hearthglyph save", path=str(path))
        if env.get("kind") != self.kind:
            raise CorruptSaveError(f"{path.name} belongs to {env.get('kind')!r}, not {self.kind!r}", path=str(path))
        if env.get("checksum") != _checksum(_jsonable(env["data"])):
            raise CorruptSaveError(f"{path.name} has been changed or damaged (checksum mismatch)", path=str(path))
        if not isinstance(env.get("version"), int):
            raise CorruptSaveError(f"{path.name} has no version", path=str(path))
        return env

    def _envelope(self, name: str) -> tuple[dict, bool]:
        """The save's envelope, falling back to the backup; returns ``(env, from_backup)``."""
        path = self.path(name)
        if not path.exists():
            raise HearthKeyError(f"no save called {name!r}", hint="see Store.list() for what there is",
                                 name=name)
        try:
            return self._read(path), False
        except CorruptSaveError as damaged:
            bak = path.with_name(path.name + ".bak")
            if self.backups and bak.exists():
                try:
                    return self._read(bak), True
                except CorruptSaveError:
                    pass
            raise damaged

    def load(self, name: str, default: Any = ..., repair: bool = True) -> Any:
        """Load a save, upgrading it through the migrations if it's from an older version.

        If the file is damaged and a good backup exists, the backup is used and (with ``repair``)
        written back as the save. The damaged file is kept as ``<name>.json.damaged``.

        :param default: returned instead of raising if there's no such save
        :raises HearthKeyError: no such save (and no ``default``)
        :raises CorruptSaveError: damaged, with no usable backup
        :raises SaveVersionError: from a newer version, or missing a migration
        """
        try:
            env, from_backup = self._envelope(name)
        except HearthKeyError:
            if default is not ...:
                return default
            raise
        data = self._migrate(env["data"], env["version"], name)
        if (from_backup or env["version"] != self.version) and repair:
            if from_backup:
                path = self.path(name)
                try:
                    os.replace(path, path.with_name(path.name + ".damaged"))
                except OSError:
                    pass
            self.save(name, data, env.get("meta"))
        return data

    def _migrate(self, data: Any, version: int, name: str) -> Any:
        if version > self.version:
            raise SaveVersionError(f"{name!r} was saved by a newer version (format {version}, this reads {self.version})",
                                   hint="update the program to load it", name=name)
        while version < self.version:
            fn = self.migrations.get(version)
            if fn is None:
                raise SaveVersionError(f"no migration from format {version} for {name!r}",
                                       hint=f"add migrations={{{version}: ...}}", name=name)
            try:
                data = fn(data)
            except Exception as e:
                raise SaveVersionError(f"migrating {name!r} from format {version} failed", cause=e,
                                       name=name) from e
            version += 1
        return data

    # ----------------------------------------------------------- browse
    def exists(self, name: str) -> bool:
        """True if there's a save called ``name``."""
        return self.path(name).exists()

    def delete(self, name: str) -> bool:
        """Delete a save (and its backup); False if there was none."""
        path = self.path(name)
        found = False
        for p in (path, path.with_name(path.name + ".bak")):
            try:
                p.unlink()
                found = True
            except FileNotFoundError:
                pass
            except OSError as e:
                raise StorageError(f"couldn't delete {p}", cause=e, path=str(p)) from e
        return found

    def list(self) -> list[SaveInfo]:
        """Every save, newest first. Damaged ones are listed with ``ok=False``."""
        folder = self.folder
        out = []
        for p in folder.glob("*.json"):
            name = p.stem
            if not _NAME.match(name):
                continue
            try:
                env = self._read(p)
                out.append(SaveInfo(name, p, env["version"], float(env.get("saved_at") or 0),
                                    env.get("meta") if isinstance(env.get("meta"), dict) else {}))
            except CorruptSaveError:
                try:
                    env, _ = self._envelope(name)
                    out.append(SaveInfo(name, p, env["version"], float(env.get("saved_at") or 0),
                                        env.get("meta") or {}, ok=False))
                except (CorruptSaveError, HearthKeyError):
                    out.append(SaveInfo(name, p, 0, p.stat().st_mtime, {}, ok=False))
            except OSError:
                continue
        return sorted(out, key=lambda i: -i.saved_at)

    def __iter__(self) -> Iterator[SaveInfo]:
        return iter(self.list())

    def __repr__(self) -> str:
        return f"Store({self.app!r}, version={self.version})"


# ================================================================== settings
class Settings:
    """User preferences with defaults, saved whenever they change.

        settings = Settings(Store("my-game"), defaults={"theme": "ember", "speed": 1.0, "sound": True})
        settings["speed"]          # 1.0 until changed
        settings["speed"] = 1.5    # saved now
        settings.reset("speed")

    Values loaded from disk that don't match the type of their default (someone edited the file
    by hand, say) fall back to the default instead of crashing your app. Keys with no default
    are kept but can only be read with :meth:`get`.
    """

    def __init__(self, store: Store, defaults: Mapping[str, Any], name: str = "settings", autosave: bool = True):
        if not isinstance(store, Store):
            raise HearthTypeError("Settings needs a Store", value=store)
        _jsonable(dict(defaults))
        self.store, self.name, self.autosave = store, name, autosave
        self.defaults = dict(defaults)
        self._values: dict[str, Any] = {}
        self.problems: list[str] = []
        try:
            loaded = store.load(name, default={})
        except (CorruptSaveError, SaveVersionError) as e:
            self.problems.append(str(e))
            loaded = {}
        if not isinstance(loaded, dict):
            self.problems.append(f"{name} wasn't a dict; using defaults")
            loaded = {}
        for k, v in loaded.items():
            if k in self.defaults and not self._fits(k, v):
                self.problems.append(f"{k}={v!r} doesn't fit (expected {type(self.defaults[k]).__name__})")
                continue
            self._values[k] = v

    def _fits(self, key: str, value: Any) -> bool:
        d = self.defaults[key]
        if d is None:
            return True
        if isinstance(d, bool):
            return isinstance(value, bool)
        if isinstance(d, float):
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        return isinstance(value, type(d)) and not (isinstance(value, bool) and not isinstance(d, bool))

    def __getitem__(self, key: str) -> Any:
        if key in self._values:
            return self._values[key]
        if key in self.defaults:
            return self.defaults[key]
        raise HearthKeyError(f"no setting called {key!r}", hint="add it to defaults", key=key)

    def get(self, key: str, default: Any = None) -> Any:
        """A value, the default for it, or ``default``."""
        try:
            return self[key]
        except HearthKeyError:
            return default

    def __setitem__(self, key: str, value: Any) -> None:
        if key in self.defaults and not self._fits(key, value):
            raise HearthTypeError(f"setting {key!r} must be {type(self.defaults[key]).__name__}, not "
                                  f"{type(value).__name__}", field=key, value=value)
        _jsonable(value)
        self._values[key] = value
        if self.autosave:
            self.save()

    def update(self, values: Mapping[str, Any] | None = None, **kw: Any) -> None:
        """Change several values and save once."""
        merged = dict(values or {}, **kw)
        for k, v in merged.items():
            if k in self.defaults and not self._fits(k, v):
                raise HearthTypeError(f"setting {k!r} must be {type(self.defaults[k]).__name__}", field=k, value=v)
        _jsonable(merged)
        self._values.update(merged)
        if self.autosave:
            self.save()

    def reset(self, key: str | None = None) -> None:
        """Back to the default (one key, or all of them)."""
        if key is None:
            self._values.clear()
        else:
            self._values.pop(key, None)
        if self.autosave:
            self.save()

    def __contains__(self, key: object) -> bool:
        return key in self._values or key in self.defaults

    def __iter__(self) -> Iterator[str]:
        return iter({**self.defaults, **self._values})

    def as_dict(self) -> dict[str, Any]:
        """Every setting with its current value."""
        return {**self.defaults, **self._values}

    def save(self) -> None:
        """Write the changed values (defaults aren't stored, so new defaults reach old users)."""
        self.store.save(self.name, self._values)

    def __repr__(self) -> str:
        return f"Settings({self.as_dict()!r})"


# ================================================================== helpers
def pack_bytes(data: bytes) -> str:
    """Compress bytes into a short JSON-safe string (for maps, explored masks and the like)."""
    import zlib
    return base64.b64encode(zlib.compress(bytes(data), 9)).decode("ascii")


def unpack_bytes(text: str) -> bytes:
    """The inverse of :func:`pack_bytes`.

    :raises CorruptSaveError: if the text isn't something :func:`pack_bytes` made
    """
    import binascii
    import zlib
    try:
        return zlib.decompress(base64.b64decode(text.encode("ascii"), validate=True))
    except (binascii.Error, zlib.error, ValueError, AttributeError) as e:
        raise CorruptSaveError("packed bytes are damaged", cause=e) from e


__all__ = ["data_dir", "config_dir", "atomic_write", "Store", "SaveInfo", "Settings", "pack_bytes", "unpack_bytes",
           "ENV_DIR"]
