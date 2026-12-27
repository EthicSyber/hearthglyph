"""Pack a program made with hearthglyph into a single file that runs anywhere Python does.

``hearthglyph pack FOLDER`` (or a single ``.py`` file) writes ``NAME.pyz``: one zip file holding the
program, the files beside it (worlds, pictures, stories, decks) and hearthglyph itself, so there's
nothing to install. Run it with ``python NAME.pyz`` on any computer with Python 3.10 or newer (or,
on macOS and Linux, mark it runnable and start it as ``./NAME.pyz``); what comes after the name is
passed on to the program, so ``python NAME.pyz --check`` works as ``python game.py --check`` does.

On its first run the packed file unpacks itself once into a folder of its own in your cache folder
(the program's files are read from there, just as they were from your folder), and every run after
that starts straight from there; ``HEARTHGLYPH_CACHE_DIR`` chooses another folder for it. A change
to the program makes a new file with a new folder, so an old copy never runs by mistake. Tests,
caches, virtual environments and version control folders are left out.
"""
from __future__ import annotations

import hashlib
import io
import os
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .errors import HearthValueError
from .term.store import atomic_write

#: What's left out of a packed folder: tests, caches, environments, version control, earlier packs.
SKIP_DIRS = {"__pycache__", ".git", ".hg", ".svn", ".venv", "venv", "env", ".pytest_cache", ".mypy_cache",
             ".ruff_cache", ".tox", "node_modules", "dist", "build", ".idea", ".vscode"}
SKIP_FILES = {"conftest.py", ".DS_Store", "Thumbs.db"}
SKIP_SUFFIXES = (".pyc", ".pyo", ".pyz", ".swp")
#: The files a folder's program may start from, in the order they're looked for.
MAINS = ("game.py", "app.py", "tool.py", "main.py", "__main__.py")
#: The most a folder may hold before packing stops to ask (a guard against packing a home folder).
MOST_FILES = 2000
MOST_BYTES = 200 * 1024 * 1024
_STAMP = (1980, 1, 1, 0, 0, 0)                     # every file gets the same date, so a pack is the same each time

_BOOT = '''#!/usr/bin/env python3
"""{name}: packed by hearthglyph {version}. Run it with Python 3.10 or newer: python {file}"""
import os, sys, zipfile
from pathlib import Path

NAME, KEY, MAIN = {name!r}, {key!r}, {main!r}


def _cache():
    if os.environ.get("HEARTHGLYPH_CACHE_DIR"):
        return Path(os.environ["HEARTHGLYPH_CACHE_DIR"]) / "packed"
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "hearthglyph" / "packed"


def _unpack():
    if sys.version_info < (3, 10):
        sys.exit(NAME + " needs Python 3.10 or newer (this is " + sys.version.split()[0] + ")")
    folder = _cache() / (NAME + "-" + KEY)
    if (folder / ".complete").exists():
        return folder
    archive = os.path.dirname(os.path.abspath(__file__))      # this file is inside the packed file
    work = folder.with_name(folder.name + ".part" + str(os.getpid()))
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.filename == "__main__.py":
                continue
            target = (work / info.filename).resolve()
            if not str(target).startswith(str(work.resolve())):
                sys.exit(NAME + ": " + info.filename + " would be unpacked outside its folder; not running it")
            z.extract(info, work)
    (work / ".complete").write_text(KEY, encoding="ascii")
    import shutil
    if folder.exists() and not (folder / ".complete").exists():
        shutil.rmtree(folder, ignore_errors=True)      # left half done by a run that was stopped
    try:
        os.replace(work, folder)
    except OSError:                                    # another run got there first
        shutil.rmtree(work, ignore_errors=True)
    return folder


def run():
    folder = _unpack()
    sys.path.insert(0, str(folder))
    sys.argv[0] = str(folder / MAIN)
    import runpy
    runpy.run_path(str(folder / MAIN), run_name="__main__")


if __name__ == "__main__":
    run()
'''


@dataclass
class Packed:
    """What :func:`pack` made: the file, what it starts from, and what went in."""
    path: Path
    main: str
    files: list[str]
    size: int
    key: str


def _wanted(rel: Path) -> bool:
    if any(part in SKIP_DIRS or (part.startswith(".") and part not in (".",)) for part in rel.parts[:-1]):
        return False
    name = rel.name
    if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES) or name.startswith("."):
        return False
    return not (name.startswith("test_") and name.endswith(".py")) and not name.endswith("_test.py")


def program_files(source: Path) -> list[Path]:
    """The files of a program to pack: everything in its folder but tests, caches and the like
    (or just the file, for a single ``.py`` file), relative to the folder."""
    if source.is_file():
        return [Path(source.name)]
    out, total = [], 0
    for root, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(files):
            path = Path(root) / name
            rel = path.relative_to(source)
            if path.is_symlink() or not _wanted(rel):
                continue
            out.append(rel)
            total += path.stat().st_size
            if len(out) > MOST_FILES or total > MOST_BYTES:
                raise HearthValueError(f"{source} holds more than {MOST_FILES} files or {MOST_BYTES // 2**20} MB",
                                       hint="pack the program's own folder, not one above it")
    return out


def toolkit_files() -> tuple[Path, list[Path]]:
    """hearthglyph's own files to carry along (all of it but the project templates), relative to
    the folder above the package."""
    package = Path(__file__).resolve().parent
    out = []
    for root, dirs, files in os.walk(package):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", "templates"))
        for name in sorted(files):
            if not name.endswith((".pyc", ".pyo")):
                out.append((Path(root) / name).relative_to(package.parent))
    return package.parent, out


def find_main(source: Path, main: str | None = None) -> str:
    """The file a program starts from: ``main`` if given, the file itself, or the first of
    :data:`MAINS` in its folder."""
    if source.is_file():
        if source.suffix != ".py":
            raise HearthValueError(f"{source} isn't a Python file", hint="pack a folder, or a .py file")
        return source.name
    if main:
        if not (source / main).is_file():
            raise HearthValueError(f"there's no {main} in {source}")
        return Path(main).as_posix()
    for name in MAINS:
        if (source / name).is_file():
            return name
    raise HearthValueError(f"{source} has none of {', '.join(MAINS)} to start from",
                           hint="name the file it starts from: hearthglyph pack FOLDER --main start.py")


def pack(source: "str | os.PathLike[str]", out: "str | os.PathLike[str] | None" = None,
         main: str | None = None) -> Packed:
    """Pack the program in ``source`` (a folder, or one ``.py`` file) into ``out`` (by default
    ``NAME.pyz`` in its folder, named after the folder or file; packed files are never packed
    again)."""
    from . import __version__
    src = Path(source).expanduser()
    if not src.exists():
        raise HearthValueError(f"there's no {src}")
    src = src.resolve()
    start = find_main(src, main)
    folder = src.parent if src.is_file() else src
    files = program_files(src)
    if "hearthglyph" in {f.parts[0] for f in files if len(f.parts) > 1}:
        raise HearthValueError(f"{src} has a folder called hearthglyph of its own",
                               hint="pack your program's folder, not hearthglyph's")
    top, kit = toolkit_files()
    stem = (src.stem if src.is_file() else src.name) or "program"
    name = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in stem).strip("-") or "program"
    target = Path(out).expanduser() if out else folder / f"{name}.pyz"
    if target.suffix != ".pyz":
        target = target.with_suffix(".pyz")
    payload: list[tuple[str, bytes]] = [(f.as_posix(), (folder / f).read_bytes()) for f in files]
    payload += [(f.as_posix(), (top / f).read_bytes()) for f in kit]
    digest = hashlib.sha256()
    for arc, data in payload:
        digest.update(arc.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    key = digest.hexdigest()[:12]
    boot = _BOOT.format(name=name, version=__version__, file=target.name, key=key, main=start)
    buf = io.BytesIO()
    buf.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arc, data in [("__main__.py", boot.encode("utf-8"))] + payload:
            info = zipfile.ZipInfo(arc, _STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    atomic_write(target, buf.getvalue())
    try:
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    return Packed(target, start, [f.as_posix() for f in files], target.stat().st_size, key)
