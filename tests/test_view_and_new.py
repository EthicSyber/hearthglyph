"""``hearthglyph view`` (the right viewer for any file) and ``hearthglyph new`` (starter projects)."""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hearthglyph.__main__ import main
from hearthglyph.errors import HearthValueError, StorageError
from hearthglyph.scaffold import TEMPLATES, new_project
from hearthglyph.term import App
from hearthglyph.term.view import DiffScene, PickAndView, ViewScene, looks_binary, views_for

ACCESS = '1.2.3.4 - - [01/Jan/2024:00:00:{s:02d} +0000] "GET /p{s} HTTP/1.0" 200 {b} "-" "x"'


@pytest.fixture
def files(tmp_path):
    (tmp_path / "access.log").write_text("\n".join(ACCESS.format(s=s, b=s * 10) for s in range(40)) + "\n", "utf-8")
    (tmp_path / "users.json").write_text(json.dumps([{"id": i, "name": f"user{i}"} for i in range(30)]), "utf-8")
    (tmp_path / "conf.json").write_text(json.dumps({"port": 80, "hosts": ["a"]}), "utf-8")
    (tmp_path / "conf2.json").write_text(json.dumps({"port": 8080, "hosts": ["a"]}), "utf-8")
    (tmp_path / "broken.json").write_text("{nope", "utf-8")
    (tmp_path / "data.csv").write_text("city,pop\nOslo,700000\nLima,9700000\n", "utf-8")
    (tmp_path / "blob.bin").write_bytes(bytes(range(256)) * 4)
    (tmp_path / "notes.md").write_text("# Notes\n\nSome *text*.\n", "utf-8")
    (tmp_path / "plain.txt").write_text("just\nsome\ntext\n", "utf-8")
    (tmp_path / "app.log").write_text("10:00 start\n10:01 ERROR boom\n", "utf-8")
    (tmp_path / "script.py").write_text("print('hi')\n", "utf-8")
    (tmp_path / "events.jsonl").write_text('{"level": "info", "msg": "a"}\n{"level": "warn", "msg": "b"}\n', "utf-8")
    with gzip.open(tmp_path / "old.log.gz", "wt", encoding="utf-8") as fh:
        fh.write("\n".join(ACCESS.format(s=s, b=s) for s in range(10)))
    (tmp_path / "accent.txt").write_bytes("café ".encode("utf-8") * 1700)      # a character cut at 8 KB
    return tmp_path


def kinds(path):
    return [n for n, _ in views_for(path)]


def test_each_file_gets_the_right_viewers(files):
    assert kinds(files / "access.log") == ["records", "lines", "hex"]
    assert kinds(files / "old.log.gz") == ["records", "lines", "hex"]
    assert kinds(files / "events.jsonl") == ["records", "lines", "hex"]
    assert kinds(files / "users.json") == ["table", "tree", "text", "hex"]
    assert kinds(files / "conf.json") == ["tree", "text", "hex"]
    assert kinds(files / "broken.json") == ["text", "hex"]
    assert kinds(files / "data.csv") == ["table", "text", "hex"]
    assert kinds(files / "blob.bin") == ["hex"]
    assert kinds(files / "notes.md") == ["markdown", "text", "hex"]
    assert kinds(files / "plain.txt") == ["text", "lines", "hex"]
    assert kinds(files / "app.log") == ["lines", "text", "hex"]
    assert kinds(files / "script.py") == ["code", "hex"]
    assert not looks_binary(files / "accent.txt") and looks_binary(files / "blob.bin")
    with pytest.raises(StorageError):
        views_for(files / "missing.txt")
    with pytest.raises(StorageError):
        views_for(files)


@pytest.mark.parametrize("name,expect", [
    ("access.log", "40 rows"), ("users.json", "user3"), ("conf.json", "port"), ("data.csv", "Lima"),
    ("blob.bin", "00000000"), ("notes.md", "Notes"), ("plain.txt", "some"), ("app.log", "boom"),
    ("script.py", "print"), ("old.log.gz", "10 rows"), ("events.jsonl", "warn"),
])
def test_every_viewer_shows_the_file(files, name, expect):
    app = App(ViewScene(files / name), headless=(90, 14))
    app.keymap.standard()
    shot = app.step()
    assert name in shot.splitlines()[0] and expect in shot


def test_v_cycles_views_and_q_quits(files):
    scene = ViewScene(files / "users.json")
    app = App(scene, headless=(80, 12))
    app.keymap.standard()
    app.step()
    seen = [scene.kind]
    for _ in range(4):
        app.feed("v")
        app.step()
        seen.append(scene.kind)
    assert seen == ["table", "tree", "text", "hex", "table"]
    assert "[table]" in app.snapshot()
    app.feed("?")
    app.step()
    assert "Another view" in app.snapshot() and "Read it again" in app.snapshot()
    app.feed("escape", "q")
    app.step()
    assert not app.running


def test_typing_a_filter_does_not_trigger_viewer_keys(files):
    scene = ViewScene(files / "access.log")
    app = App(scene, headless=(100, 14))
    app.step()
    app.feed("/", *"path ~ v", "enter")              # "v" goes into the filter, not to "another view"
    app.step()
    assert scene.kind == "records" and scene.widget.query == "path ~ v"


def test_start_with_a_view_and_follow(files):
    with pytest.raises(HearthValueError):
        ViewScene(files / "data.csv", kind="tree")
    scene = ViewScene(files / "data.csv", kind="hex")
    assert scene.kind == "hex"
    log = files / "app.log"
    scene = ViewScene(log, follow=True)
    app = App(scene, headless=(80, 8))
    app.step()
    assert scene.kind == "lines" and scene.widget.follower is not None and "following" in app.snapshot()
    with open(log, "a", encoding="utf-8") as fh:
        fh.write("10:02 WARN later\n")
    for _ in range(15):
        app.step(0.05)
    assert "later" in app.snapshot()
    app.feed("F")
    app.step()
    assert scene.widget.follower is None
    app.feed("v")                                      # following stops when the view changes
    app.step()
    assert scene.kind == "text"


def test_a_viewer_that_fails_says_so(files):
    bad = files / "data.csv"
    scene = ViewScene(bad)
    app = App(scene, headless=(80, 8))
    bad.write_bytes(b"\xff\xfe")                       # changed underneath us
    scene.views[0] = ("table", lambda p, a: 1 / 0)
    app.feed("r")
    app.step()
    assert "couldn't show it as table" in app.snapshot()
    app.feed("v")
    app.step()
    assert scene.kind == "text" and scene.error is None


def test_comparing_two_files(files):
    app = App(DiffScene(files / "conf.json", files / "conf2.json"), headless=(80, 10))
    shot = app.step()
    assert "conf.json → conf2.json" in shot and '"port": 8080' in shot
    with pytest.raises(HearthValueError):
        DiffScene(files / "blob.bin", files / "conf.json")
    with pytest.raises(StorageError):
        DiffScene(files / "nope", files / "conf.json")


def test_picking_a_file_then_coming_back(files):
    app = App(PickAndView(files), headless=(90, 20))
    app.step()
    assert type(app.scene).__name__ == "FilePicker"
    app.feed(*"data.csv", "enter")
    app.step()
    assert isinstance(app.scene, ViewScene) and app.scene.path.name == "data.csv"
    app.feed("q")
    app.step()
    assert type(app.scene).__name__ == "FilePicker"
    app.feed("escape")
    app.step()
    assert not app.running


# ------------------------------------------------------------------ the command line
def test_cli_view_errors(files, capsys):
    with pytest.raises(SystemExit):
        main(["view", "a", "b", "c"])
    assert main(["view", str(files / "missing.log")]) == 1
    assert "no such file" in capsys.readouterr().err


# ------------------------------------------------------------------ new
@pytest.mark.parametrize("template", ["app", "tool"])    # adventures: test_adventures; platformer: below
def test_new_projects_work_and_their_tests_pass(tmp_path, template):
    folder = tmp_path / "My Thing"
    files = new_project(folder, template)
    names = {p.name for p in files}
    main_file = "app.py" if template == "app" else "tool.py"
    assert {main_file, f"test_{main_file}", "conftest.py", "README.md", "requirements.txt",
            "pyproject.toml"} == names
    text = (folder / main_file).read_text("utf-8")
    assert "My Thing" in text and "{title}" not in text and "{slug}" not in text
    compile(text, main_file, "exec")
    readme = (folder / "README.md").read_text("utf-8")
    assert f"python {main_file}" in readme and "--record demo.gif" in readme
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    assert " passed" in run.stdout


def test_new_names_the_project_folder_whatever_order_the_files_come_in(tmp_path, capsys, monkeypatch):
    folder = tmp_path / "proj"
    files = [folder / "art" / "hero.json", folder / "conftest.py", folder / "README.md"]   # Windows sorts art first
    monkeypatch.setattr("hearthglyph.scaffold.new_project", lambda name, template: files)
    assert main(["new", str(folder), "--template", "platformer"]) == 0
    out = capsys.readouterr().out
    assert f"made {folder}:" in out and "  art/hero.json" in out and "  conftest.py" in out


def test_a_new_platformer_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "kindle run"
    assert main(["new", str(folder), "--template", "platformer"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --dev" in out and "art/hero.json" in out and "level.txt" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "level.txt", "art/hero.json"}
    for name in ("game.py", "test_game.py", "README.md", "requirements.txt"):
        text = (folder / name).read_text("utf-8")
        assert "__TITLE__" not in text and "__SLUG__" not in text and "__VERSION__" not in text
    game = (folder / "game.py").read_text("utf-8")
    assert 'TITLE = "Kindle run"' in game and 'GAME = "kindle-run"' in game
    from hearthglyph import __version__
    assert (folder / "requirements.txt").read_text("utf-8") == f"hearthglyph>={__version__}\n"
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "10 passed" in run.stdout
    assert "platformer" in TEMPLATES


def test_a_new_dungeon_crawl_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "dark halls"
    assert main(["new", str(folder), "--template", "dungeon"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --edit" in out and "levels/1-gate.txt" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "levels/1-gate.txt", "levels/2-vault.txt"}
    game = (folder / "game.py").read_text("utf-8")
    assert 'TITLE = "Dark halls"' in game and 'GAME = "dark-halls"' in game and "__TITLE__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "7 passed" in run.stdout
    assert "dungeon" in TEMPLATES


def test_a_new_shooter_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "bone yard"
    assert main(["new", str(folder), "--template", "shooter"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --armoury" in out and "levels/1-the-yard.json" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml", "levels/armoury.json",
                     "levels/1-the-yard.json", "levels/2-the-vault.json", "levels/models/crawler.obj", "levels/models/axe.obj"}
    game = (folder / "game.py").read_text("utf-8")
    assert 'TITLE = "Bone yard"' in game and 'GAME = "bone-yard"' in game and "__TITLE__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=240)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "7 passed" in run.stdout
    assert "shooter" in TEMPLATES


def test_a_new_strategy_game_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "iron plain"
    assert main(["new", str(folder), "--template", "strategy"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --units" in out and "maps/1-meadow.json" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "rules.json", "maps/1-meadow.json", "maps/2-ridges.json", "missions/1-outpost.json"}
    game = (folder / "game.py").read_text("utf-8")
    assert 'TITLE = "Iron plain"' in game and 'GAME = "iron-plain"' in game and "__TITLE__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=240)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "6 passed" in run.stdout
    assert "strategy" in TEMPLATES


def test_a_new_tactics_game_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "river march"
    assert main(["new", str(folder), "--template", "tactics"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --jobs" in out and "python game.py --edit" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "jobs.json", "battles/1-the-crossing.json", "battles/2-the-mill.json"}
    game = (folder / "game.py").read_text("utf-8")
    assert 'TITLE = "River march"' in game and 'GAME = "river-march"' in game and "__TITLE__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=240)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "5 passed" in run.stdout
    assert "tactics" in TEMPLATES


def test_a_new_fighting_game_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "back alley"
    assert main(["new", str(folder), "--template", "fighter"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --edit fighters/1-ash.json" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "endings.json", "fighters/1-ash.json", "fighters/2-cinder.json", "stages/1-the-yard.json"}
    game = (folder / "game.py").read_text("utf-8")
    assert "--host" in game and "--join" in game
    assert 'TITLE = "Back alley"' in game and 'game="back-alley"' in game and "__TITLE__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "6 passed" in run.stdout
    assert "fighter" in TEMPLATES


def test_a_new_roguelike_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "kobold hole"
    assert main(["new", str(folder), "--template", "roguelike"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --monsters" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "game.json", "monsters.json", "loot.json"}
    assert '"name": "Kobold hole"' in (folder / "game.json").read_text("utf-8")
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "4 passed" in run.stdout
    assert "roguelike" in TEMPLATES


def test_new_refuses_to_overwrite(tmp_path, capsys):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "x.txt").write_text("mine", "utf-8")
    with pytest.raises(StorageError):
        new_project(tmp_path / "taken")
    with pytest.raises(HearthValueError):
        new_project(tmp_path / "fresh", "game")
    assert main(["new", str(tmp_path / "taken")]) == 1
    assert "isn't empty" in capsys.readouterr().err
    assert main(["new", str(tmp_path / "ok"), "--template", "tool"]) == 0
    out = capsys.readouterr().out
    assert "tool.py" in out and "pytest" in out
    with pytest.raises(SystemExit):
        main(["new"])


def test_pilot_waits_for_background_work(pilot):
    import threading
    from hearthglyph.term import Scene

    class Slow(Scene):
        text = "working"

        def on_enter(self):
            threading.Timer(0.1, lambda: self.app.call_soon(setattr, self, "text", "done")).start()

        def draw(self, s):
            s.text(0, 0, self.text)
    p = pilot(Slow(), size=(20, 3))
    assert p.wait_for("done") is p
    with pytest.raises(AssertionError, match="didn't happen"):
        p.wait_for(lambda: False, timeout=0.05)


def test_a_new_rhythm_game_plays_and_its_tests_pass(tmp_path, capsys):
    folder = tmp_path / "night drums"
    assert main(["new", str(folder), "--template", "rhythm"]) == 0
    out = capsys.readouterr().out
    assert "python game.py --tracker 1" in out and "python game.py --beat" in out
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     "songs/1-first-light.json", "songs/2-ember-run.json"}
    game = (folder / "game.py").read_text("utf-8")
    assert 'TITLE = "Night drums"' in game and 'GAME = "night-drums"' in game and "__TITLE__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=240)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "3 passed" in run.stdout
    assert "rhythm" in TEMPLATES


def _new_project_passes(tmp_path, capsys, template, name, expect_files, expect_next, passed=3):
    folder = tmp_path / name
    assert main(["new", str(folder), "--template", template]) == 0
    out = capsys.readouterr().out
    assert all(line in out for line in expect_next)
    names = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert names == {"game.py", "test_game.py", "conftest.py", "README.md", "requirements.txt", "pyproject.toml",
                     *expect_files}
    game = (folder / "game.py").read_text("utf-8")
    title = name[:1].upper() + name[1:]
    assert f'TITLE = "{title}"' in game and "__TITLE__" not in game and "__SLUG__" not in game
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root)}
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=folder,
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=240)
    assert run.returncode == 0, run.stdout + run.stderr
    assert f"{passed} passed" in run.stdout
    assert template in TEMPLATES


def test_a_new_falling_block_game_plays_and_its_tests_pass(tmp_path, capsys):
    _new_project_passes(tmp_path, capsys, "blocks", "night bricks", {"pieces.json"}, ["python game.py --pieces"])


def test_a_new_match_three_game_plays_and_its_tests_pass(tmp_path, capsys):
    _new_project_passes(tmp_path, capsys, "match", "garden gems", {"pieces.json"}, ["python game.py"])


def test_a_new_visual_novel_reads_and_its_tests_pass(tmp_path, capsys):
    _new_project_passes(tmp_path, capsys, "novel", "gull point", {
        "story.story", "backgrounds.py", "portraits/ada.json", "portraits/ada-worried.json", "portraits/wren.json",
        "portraits/wren-glad.json", "story.es.story"}, ["python game.py --edit"], passed=5)
    folder = tmp_path / "gull point"
    story = (folder / "story.story").read_text("utf-8")
    assert "title: Gull point" in story and "__TITLE__" not in story
    spanish = (folder / "story.es.story").read_text("utf-8")
    assert "title: Gull point\n= Gull point\n" in spanish and "__TITLE__" not in spanish


def test_a_new_deckbuilder_plays_and_its_tests_pass(tmp_path, capsys):
    pictures = {f"pictures/{n}.json" for n in ("arrow", "bark", "flare", "guard", "king", "knight", "oak", "step",
                                                 "strike", "warden", "wisp", "wolf")}
    _new_project_passes(tmp_path, capsys, "deck", "thorn wood", {"deck.json", "backdrop.py", *pictures},
                        ["python game.py --check", "hearthglyph spriteedit pictures/wolf.json"], passed=4)
    folder = tmp_path / "thorn wood"
    assert '"title": "Thorn wood"' in (folder / "deck.json").read_text("utf-8")


def test_a_new_metroidvania_can_be_finished_and_its_tests_pass(tmp_path, capsys):
    pictures = {f"pictures/{n}.json" for n in (
        "bat", "crawler", "heart", "shrine", "spitter", "wyrm", "power-climb", "power-double",
        *(f"hero-{p}" for p in ("stand", "run", "jump", "fall", "cling", "strike", "hurt")))}
    _new_project_passes(tmp_path, capsys, "vania", "lantern mine", {"world.json", "backdrop.py", *pictures},
                        ["python game.py --check", "hearthglyph spriteedit pictures/hero-stand.json"], passed=6)
    folder = tmp_path / "lantern mine"
    assert '"title": "Lantern mine"' in (folder / "world.json").read_text("utf-8")


def test_a_new_road_racer_plays_and_its_tests_pass(tmp_path, capsys):
    _new_project_passes(tmp_path, capsys, "racer", "dusk run", {"course.json"}, ["python game.py"])


def test_a_new_shoot_em_up_plays_and_its_tests_pass(tmp_path, capsys):
    _new_project_passes(tmp_path, capsys, "shmup", "star wing", {"waves.json"}, ["python game.py"])
