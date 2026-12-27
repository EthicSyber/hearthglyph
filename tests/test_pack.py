"""Packing a program into one runnable file: what goes in, what's left out, and that it runs."""
import os
import subprocess
import sys
import zipfile

import pytest

from hearthglyph.__main__ import main
from hearthglyph.errors import HearthValueError
from hearthglyph.pack import find_main, pack, program_files

GAME = '''import sys
from pathlib import Path
import hearthglyph
here = Path(__file__).resolve().parent
print("words:", (here / "data" / "words.txt").read_text(encoding="utf-8").strip(), "| args:", sys.argv[1:],
      "| kit:", Path(hearthglyph.__file__).resolve().parent.parent == here)
'''


def project(folder):
    (folder / "data").mkdir(parents=True)
    (folder / "game.py").write_text(GAME, encoding="utf-8")
    (folder / "data" / "words.txt").write_text("from the folder", encoding="utf-8")
    (folder / "test_game.py").write_text("def test_it(): pass\n", encoding="utf-8")
    (folder / "conftest.py").write_text("", encoding="utf-8")
    for skipped in ("__pycache__", ".venv/lib", ".git"):
        (folder / skipped).mkdir(parents=True)
        (folder / skipped / "x.py").write_text("", encoding="utf-8")
    return folder


def run(pyz, cache, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["HEARTHGLYPH_CACHE_DIR"] = str(cache)
    return subprocess.run([sys.executable, "-I", str(pyz), *args], capture_output=True, text=True,
                          encoding="utf-8", env=env, timeout=120, cwd=str(cache.parent))


def test_a_folder_packs_without_its_tests_caches_or_environments(tmp_path):
    folder = project(tmp_path / "my game")
    assert sorted(f.as_posix() for f in program_files(folder)) == ["data/words.txt", "game.py"]
    done = pack(folder)
    assert done.path == folder / "my-game.pyz" and done.main == "game.py"
    names = zipfile.ZipFile(done.path).namelist()
    assert "__main__.py" in names and "game.py" in names and "hearthglyph/term/app.py" in names
    assert not any(n.startswith(("hearthglyph/templates/", ".venv", ".git")) or "__pycache__" in n
                   or n.endswith(("test_game.py", "conftest.py")) for n in names)
    assert pack(folder).path.read_bytes() == done.path.read_bytes()      # the same every time
    assert "my-game.pyz" not in [f.name for f in program_files(folder)]   # never packed into itself


def test_the_packed_file_runs_on_its_own_and_reads_its_files(tmp_path):
    done = pack(project(tmp_path / "game"))
    cache = tmp_path / "cache"
    first = run(done.path, cache, "--check", "x")
    assert first.returncode == 0, first.stderr
    assert "words: from the folder | args: ['--check', 'x'] | kit: True" in first.stdout   # its own hearthglyph
    unpacked = cache / "packed" / f"game-{done.key}"
    assert (unpacked / ".complete").exists()
    (unpacked / "data" / "words.txt").write_text("from the cache", encoding="utf-8")   # later runs start from here
    assert "words: from the cache" in run(done.path, cache).stdout


def test_a_half_unpacked_folder_is_unpacked_again(tmp_path):
    done = pack(project(tmp_path / "game"))
    cache = tmp_path / "cache"
    half = cache / "packed" / f"game-{done.key}"
    half.mkdir(parents=True)
    (half / "game.py").write_text("print('broken')", encoding="utf-8")
    out = run(done.path, cache)
    assert "words: from the folder" in out.stdout and (half / ".complete").exists()


def test_what_a_program_starts_from(tmp_path):
    folder = tmp_path / "tool"
    folder.mkdir()
    with pytest.raises(HearthValueError, match="to start from"):
        find_main(folder)
    (folder / "app.py").write_text("", encoding="utf-8")
    (folder / "begin.py").write_text("", encoding="utf-8")
    assert find_main(folder) == "app.py" and find_main(folder, "begin.py") == "begin.py"
    with pytest.raises(HearthValueError, match="there's no"):
        find_main(folder, "missing.py")
    (folder / "notes.txt").write_text("", encoding="utf-8")
    with pytest.raises(HearthValueError, match="isn't a Python file"):
        find_main(folder / "notes.txt")
    single = pack(folder / "begin.py")
    assert single.files == ["begin.py"] and single.path.name == "begin.pyz"
    (folder / "hearthglyph").mkdir()
    (folder / "hearthglyph" / "x.py").write_text("", encoding="utf-8")
    with pytest.raises(HearthValueError, match="hearthglyph of its own"):
        pack(folder)


def test_the_pack_command(tmp_path, capsys):
    folder = project(tmp_path / "game")
    assert main(["pack", str(folder), "--out", str(tmp_path / "out" / "shipped")]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "out" / "shipped.pyz").exists()
    assert "2 of the program's files and hearthglyph" in out and "python " in out
