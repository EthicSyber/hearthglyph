"""Recording to asciicast and GIF, scripted recordings, playback, and the CLI options."""
import io
import json

import re

import pytest

from hearthglyph import errors as E
from hearthglyph.term import App, Key, Scene
from hearthglyph.term.record import parse_script, play, record_script


class Counter(Scene):
    animated = True

    def __init__(self):
        self.n = 0
        self.t = 0.0

    def handle(self, ev):
        if isinstance(ev, Key) and ev == "+":
            self.n += 1
            return True
        if isinstance(ev, Key) and ev == "q":
            self.app.quit()
            self.app.stack.clear()
            return True
        return False

    def update(self, dt):
        self.t += dt

    def draw(self, s):
        s.text(1, 1, f"count {self.n}")
        s.text(1, 2, "tick" if int(self.t * 2) % 2 else "tock")


def _screen_text(events, width, height):
    """Replay the cursor moves and text in a recording onto a grid (enough of a terminal for tests)."""
    grid = [[" "] * width for _ in range(height)]
    x = y = 0
    for _, _, out in events:
        for m in re.finditer(r"\x1b\[(\d+);(\d+)H|\x1b\[[0-9;?]*[A-Za-z]|([^\x1b])", out):
            if m.group(1):
                y, x = int(m.group(1)) - 1, int(m.group(2)) - 1
            elif m.group(3):
                if 0 <= y < height and 0 <= x < width:
                    grid[y][x] = m.group(3)
                x += 1
    return "\n".join("".join(r) for r in grid)


def _cast(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return json.loads(lines[0]), [json.loads(x) for x in lines[1:]]


def test_record_script_to_cast(tmp_path):
    out = record_script(Counter(), tmp_path / "c.cast", "wait:0.5 + + type:++ wait:1.2", size=(30, 6), fps=10)
    header, events = _cast(out)
    assert header["version"] == 2 and header["width"] == 30 and header["height"] == 6
    early = _screen_text(events[:1], 30, 6)
    final = _screen_text(events, 30, 6)
    assert "count 0" in early and "count 4" in final and ("tick" in final or "tock" in final)
    times = [e[0] for e in events]
    assert times == sorted(times) and 1.5 < times[-1] < 3.5
    assert all(e[1] == "o" for e in events)


def test_identical_frames_are_merged(tmp_path):
    class Still(Scene):
        animated = True

        def draw(self, s):
            s.text(0, 0, "nothing moves")
    out = record_script(Still(), tmp_path / "s.cast", "wait:3", size=(20, 3), fps=15)
    _, events = _cast(out)
    assert len([e for e in events if e[2]]) == 1 and events[-1][0] >= 3


def test_gif_recording(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    out = record_script(Counter(), tmp_path / "c.gif", "wait:0.6 + wait:0.6", size=(24, 5), fps=10)
    im = Image.open(out)
    assert im.format == "GIF" and im.n_frames >= 2 and im.size[0] > 24 * 8


def test_app_record_and_stop(tmp_path):
    app = App(Counter(), headless=(20, 4))
    app.record(tmp_path / "a.cast", fps=10)
    with pytest.raises(E.StateError):
        app.record(tmp_path / "b.cast")
    for _ in range(5):
        app.feed("+")
        app.step(dt=0.2)
    path = app.stop_recording()
    assert path == tmp_path / "a.cast" and "count 5" in _screen_text(_cast(path)[1], 20, 4)
    assert app.stop_recording() is None


def test_bad_recordings(tmp_path):
    app = App(Counter(), headless=(20, 4))
    for bad in ("x.mp4", "x"):
        with pytest.raises(E.HearthValueError):
            app.record(tmp_path / bad)
    with pytest.raises(E.HearthValueError):
        app.record(tmp_path / "x.cast", fps=0)
    with pytest.raises(E.KeySpecError) as info:
        parse_script("entr")
    assert "enter" in str(info.value)
    with pytest.raises(E.HearthValueError):
        parse_script("wait:soon")
    assert parse_script('type:"a b" wait:0.5 ctrl+p') == [("key", "a"), ("key", "space"), ("key", "b"),
                                                          ("wait", 0.5), ("key", "ctrl+p")]


def test_play(tmp_path):
    path = record_script(Counter(), tmp_path / "c.cast", "+ wait:0.3", size=(20, 4))
    out = io.StringIO()
    play(path, out=out)
    assert "count" in out.getvalue() and out.getvalue().endswith("\n")
    assert "count 1" in _screen_text([(0, "o", out.getvalue())], 20, 4)
    (tmp_path / "bad.cast").write_text("not json", encoding="utf-8")
    with pytest.raises(E.CorruptSaveError):
        play(tmp_path / "bad.cast", out=io.StringIO())
    with pytest.raises(E.StorageError):
        play(tmp_path / "missing.cast", out=io.StringIO())
    with pytest.raises(E.HearthValueError):
        play(path, speed=0)


def test_cli_headless_recording(tmp_path, capsys):
    from hearthglyph.__main__ import main
    out = tmp_path / "chase.cast"
    assert main(["chase", "--seed", "3", "--record", str(out), "--headless", "80x24",
                 "--keys", "wait:1 enter left wait:0.3"]) == 0
    assert out.exists() and "recorded" in capsys.readouterr().out
    script = tmp_path / "mine.py"
    script.write_text("from hearthglyph.term import Scene\n"
                      "class S(Scene):\n    def draw(self, s):\n        s.text(0, 0, 'hello from a file')\n"
                      "def make_scene():\n    return S()\n", encoding="utf-8")
    out2 = tmp_path / "mine.cast"
    assert main([str(script), "--record", str(out2), "--headless", "40x5", "--keys", "wait:0.2"]) == 0
    assert "hello from a file" in out2.read_text(encoding="utf-8")
    assert main(["play", str(out2), "--speed", "100"]) == 0
    with pytest.raises(SystemExit):
        main(["chase", "--headless", "80x24"])                       # --headless without --record
    with pytest.raises(SystemExit):
        main(["chase", "--record", str(out), "--headless", "huge"])
    assert main(["chase", "--record", str(tmp_path / "x.mp4"), "--headless", "80x24"]) == 1


@pytest.mark.parametrize("ext", ["cast", "gif"])
def test_recording_survives_resizes_and_chaos(tmp_path, ext):
    if ext == "gif":
        pytest.importorskip("PIL")
    import random
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.term import Mouse, Paste, Resize
    rng = random.Random(5)
    app = App(ShowcaseScene(), headless=(80, 24))
    app.record(tmp_path / f"chaos.{ext}", fps=10)
    for i in range(120):
        r = rng.random()
        if r < 0.1:
            app.feed(Resize(rng.choice([20, 60, 120]), rng.choice([6, 20, 40])))
        elif r < 0.2:
            app.feed(Mouse(rng.randrange(80), rng.randrange(24), "left", "press"))
        elif r < 0.25:
            app.feed(Paste("🔥 wide 漢字"))
        else:
            app.feed(rng.choice(["alt+1", "alt+2", "alt+8", "tab", "down", "x", "ctrl+p", "escape", "enter"]))
        app.step(dt=0.05)
    path = app.stop_recording()
    assert path.exists() and path.stat().st_size > 1000
