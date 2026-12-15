"""Storage (folders, atomic writes, versioned saves, settings) and undo/redo history."""
import json
import os

import pytest

from hearthglyph import errors as E
from hearthglyph.term.history import History
from hearthglyph.term.store import (Settings, Store, atomic_write, config_dir, data_dir, pack_bytes,
                                    unpack_bytes)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path))
    return tmp_path


# ------------------------------------------------------------------- folders
def test_data_dir_override_and_names(isolated):
    assert data_dir("my-game") == isolated / "my-game" and (isolated / "my-game").is_dir()
    assert config_dir("my-game") == isolated / "my-game"
    for bad in ("", "../up", "a/b", ".", "x" * 80, 5):
        with pytest.raises((E.HearthValueError, E.HearthTypeError)):
            data_dir(bad)


def test_platform_folders(monkeypatch, tmp_path):
    import hearthglyph.term.store as st
    monkeypatch.delenv("HEARTHGLYPH_DATA_DIR")
    monkeypatch.setattr(st.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(st.sys, "platform", "darwin")
    assert data_dir("g", create=False) == tmp_path / "Library" / "Application Support" / "g"
    monkeypatch.setattr(st.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xd"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xc"))
    assert data_dir("g", create=False) == tmp_path / "xd" / "g"
    assert config_dir("g", create=False) == tmp_path / "xc" / "g"


# -------------------------------------------------------------- atomic write
def test_atomic_write_replaces_and_backs_up(tmp_path):
    p = tmp_path / "sub" / "f.txt"
    atomic_write(p, "one")
    atomic_write(p, b"two", backup=True)
    assert p.read_text(encoding="utf-8") == "two" and (tmp_path / "sub" / "f.txt.bak").read_text(encoding="utf-8") == "one"
    assert not [f for f in os.listdir(p.parent) if f.endswith(".tmp")]
    with pytest.raises(E.HearthTypeError):
        atomic_write(p, 42)


def test_atomic_write_failure_keeps_the_old_file(tmp_path, monkeypatch):
    p = tmp_path / "f.txt"
    atomic_write(p, "safe")

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(E.StorageError) as info:
        atomic_write(p, "new")
    assert isinstance(info.value.cause, OSError)
    monkeypatch.undo()
    assert p.read_text(encoding="utf-8") == "safe" and not list(tmp_path.glob("*.tmp"))


# -------------------------------------------------------------------- store
def test_save_load_list_delete():
    s = Store("game")
    s.save("slot1", {"level": 3, "items": ["sword"]}, meta={"title": "Floor 3"})
    s.save("slot2", [1, 2, 3])
    assert s.load("slot1") == {"level": 3, "items": ["sword"]}
    names = [i.name for i in s.list()]
    assert set(names) == {"slot1", "slot2"} and names[0] == "slot2"         # newest first
    info = next(i for i in s if i.name == "slot1")
    assert info.meta == {"title": "Floor 3"} and info.version == 1 and info.ok and info.when != "?"
    assert s.exists("slot2") and s.delete("slot2") and not s.exists("slot2") and not s.delete("slot2")
    with pytest.raises(E.HearthKeyError):
        s.load("nope")
    assert s.load("nope", default=None) is None


def test_bad_names_and_data():
    s = Store("game")
    for bad in ("", "../x", "a/b", "x" * 80):
        with pytest.raises(E.HearthValueError):
            s.save(bad, {})
    with pytest.raises(E.HearthTypeError):
        s.save("x", {"set": {1, 2}})
    with pytest.raises(E.HearthTypeError):
        s.save("x", float("nan"))
    with pytest.raises(E.HearthValueError):
        Store("game", version=0)
    with pytest.raises(E.HearthValueError):
        Store("game", version=2, migrations={2: lambda d: d})


def test_migrations_upgrade_and_rewrite():
    Store("game", version=1).save("s", {"hp": 10})
    calls = []

    def v1(d):
        calls.append(1)
        return {**d, "mp": 0}

    def v2(d):
        calls.append(2)
        return {**d, "gold": 5}
    s3 = Store("game", version=3, migrations={1: v1, 2: v2})
    assert s3.load("s") == {"hp": 10, "mp": 0, "gold": 5} and calls == [1, 2]
    assert s3.load("s") == {"hp": 10, "mp": 0, "gold": 5} and calls == [1, 2]   # rewritten at v3
    with pytest.raises(E.SaveVersionError):
        Store("game", version=2).load("s")                                       # from the future
    Store("game", version=1).save("t", {})
    with pytest.raises(E.SaveVersionError) as info:
        Store("game", version=2).load("t")
    assert "migration" in str(info.value)
    bad = Store("game", version=2, migrations={1: lambda d: d["missing"]})
    with pytest.raises(E.SaveVersionError) as info:
        bad.load("t")
    assert isinstance(info.value.cause, KeyError)


@pytest.mark.parametrize("damage", ["truncate", "garbage", "edit", "empty", "binary", "not-a-save", "wrong-kind"])
def test_damaged_saves_recover_from_backup(damage):
    s = Store("game")
    s.save("s", {"v": 1})
    s.save("s", {"v": 2})                         # the {"v": 1} copy is now the backup
    p = s.path("s")
    text = p.read_text("utf-8")
    p.write_bytes({
        "truncate": text[: len(text) // 2].encode(),
        "garbage": b"{{{{",
        "edit": text.replace('"v":2', '"v":99').encode(),
        "empty": b"",
        "binary": b"\xff\xfe\x00",
        "not-a-save": json.dumps({"v": 2}).encode(),
        "wrong-kind": text.replace('"kind":"game"', '"kind":"other"').encode(),
    }[damage])
    infos = s.list()
    assert infos[0].name == "s" and not infos[0].ok
    assert s.load("s") == {"v": 1}                # the backup
    assert (p.parent / "s.json.damaged").exists()
    assert s.list()[0].ok and s.load("s") == {"v": 1}


def test_damaged_without_backup_raises():
    s = Store("game", backups=False)
    s.save("s", {"v": 1})
    s.path("s").write_text("nope", encoding="utf-8")
    with pytest.raises(E.CorruptSaveError) as info:
        s.load("s")
    assert "valid JSON" in str(info.value)
    assert isinstance(info.value, E.StorageError) and isinstance(info.value, E.HearthOSError)


def test_store_folder_and_unicode(tmp_path):
    s = Store("game", folder=tmp_path / "saves")
    s.save("slot", {"name": "Kindle 🔥"})
    assert s.load("slot") == {"name": "Kindle 🔥"} and (tmp_path / "saves" / "slot.json").exists()


# ------------------------------------------------------------------ settings
def test_settings_defaults_save_and_reload():
    store = Store("game")
    s = Settings(store, {"theme": "ember", "speed": 1.0, "sound": True, "name": None})
    assert s["theme"] == "ember" and "speed" in s and list(s) == ["theme", "speed", "sound", "name"]
    s["speed"] = 2                                # ints fit a float default
    s.update(theme="frost", sound=False)
    again = Settings(store, {"theme": "ember", "speed": 1.0, "sound": True, "name": None, "new": 3})
    assert again.as_dict() == {"theme": "frost", "speed": 2, "sound": False, "name": None, "new": 3}
    again.reset("theme")
    assert Settings(store, {"theme": "ember"})["theme"] == "ember"
    with pytest.raises(E.HearthTypeError):
        s["sound"] = "yes"
    with pytest.raises(E.HearthTypeError):
        s["speed"] = True
    with pytest.raises(E.HearthKeyError):
        s["nope"]
    assert s.get("nope", 7) == 7


def test_settings_survive_bad_files():
    store = Store("game")
    store.save("settings", {"speed": "fast", "sound": 1, "extra": [1]})
    s = Settings(store, {"speed": 1.0, "sound": True})
    assert s["speed"] == 1.0 and s["sound"] is True and s.get("extra") == [1] and len(s.problems) == 2
    store.path("settings").write_text("broken", encoding="utf-8")
    (store.path("settings").parent / "settings.json.bak").unlink(missing_ok=True)
    s = Settings(store, {"speed": 1.0})
    assert s["speed"] == 1.0 and s.problems


def test_pack_bytes_round_trip():
    data = bytes(range(256)) * 10
    assert unpack_bytes(pack_bytes(data)) == data
    assert len(pack_bytes(bytearray(4000))) < 100
    with pytest.raises(E.CorruptSaveError):
        unpack_bytes("not base64!!")


# ------------------------------------------------------------------- history
def test_history_undo_redo_and_labels():
    grid = {}
    seen = []
    h = History(on_change=lambda hist: seen.append(len(hist)))

    def paint(k, v):
        old = grid.get(k)
        h.do(f"paint {k}", lambda: grid.__setitem__(k, v),
             lambda: grid.pop(k) if old is None else grid.__setitem__(k, old))
    paint("a", 1)
    paint("a", 2)
    paint("b", 3)
    assert grid == {"a": 2, "b": 3} and h.undo_label == "paint b"
    assert h.undo() == "paint b" and grid == {"a": 2}
    assert h.undo() == "paint a" and grid == {"a": 1}
    assert h.redo() == "paint a" and grid == {"a": 2} and h.redo_label == "paint b"
    paint("c", 4)                                  # a new change drops the redo stack
    assert not h.can_redo and h.redo() is None
    while h.can_undo:
        h.undo()
    assert grid == {} and h.undo() is None and seen


def test_history_groups_limit_and_dirty():
    vals = []
    h = History(limit=3)
    with h.group("stroke"):
        for i in range(5):
            h.do("add", lambda i=i: vals.append(i), vals.pop)
    assert vals == [0, 1, 2, 3, 4] and len(h) == 1
    h.undo()
    assert vals == []
    h.redo()
    assert vals == [0, 1, 2, 3, 4]
    h.mark_saved()
    assert not h.dirty
    for i in range(5):
        h.do("add", lambda i=i: vals.append(i), vals.pop)
    assert len(h) == 3 and h.dirty
    with pytest.raises(RuntimeError):
        with h.group("boom"):
            h.do("add", lambda: vals.append("x"), vals.pop)
            raise RuntimeError
    assert vals[-1] != "x" and len(h) == 3          # the failed group was rolled back
    h2 = History()
    h2.do("a", lambda: None, lambda: None)
    h2.mark_saved()
    h2.undo()
    assert h2.dirty
    h2.do("b", lambda: None, lambda: None)            # branched away from the saved state
    assert h2.dirty
    h2.clear()
    assert not h2.dirty and not h2.can_undo
    with pytest.raises(E.HearthValueError):
        History(limit=0)
    with pytest.raises(E.HearthTypeError):
        h2.do("x", None, None)
    with h2.group("outer"):
        with pytest.raises(E.StateError):
            h2.undo()


def test_atomic_write_uses_normal_permissions(tmp_path):
    import stat as st
    if os.name != "posix":
        pytest.skip("POSIX permissions")
    p = tmp_path / "new.txt"
    atomic_write(p, "x")
    mask = os.umask(0o022)
    os.umask(mask)
    assert st.S_IMODE(p.stat().st_mode) == 0o666 & ~mask
    p.chmod(0o640)
    atomic_write(p, "y")                           # an existing file keeps its permissions
    assert st.S_IMODE(p.stat().st_mode) == 0o640
