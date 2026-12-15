"""The pytest plugin: pilot and snapshot fixtures (tested from the outside with pytester)."""
from hearthglyph.term import Key, Scene


class Counter(Scene):
    def __init__(self):
        self.n = 0

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("+", "space"):
            self.n += 1
            return True
        return False

    def draw(self, s):
        s.text(2, 1, f"Count: {self.n}")
        s.text(2, 3, "[ Reset ]")


def test_pilot_drives_an_app(pilot):
    p = pilot(Counter(), size=(30, 6))
    p.press("+", "+").type("+ +")
    assert "Count: 5" in p and p.find("Reset") == (4, 3) and p.lines[1] == "  Count: 5"
    p.wait(0.5).resize(40, 8).paste("x").scroll("Count")
    assert p.running and p.scene.n == 5
    try:
        p.click("Not there")
    except AssertionError as e:
        assert "isn't on screen" in str(e)
    else:
        raise AssertionError("expected a failure")


def test_pilot_isolates_saved_data(pilot):
    import os
    from hearthglyph.term import data_dir
    pilot(Counter())
    assert str(data_dir("x")).startswith(os.environ["HEARTHGLYPH_DATA_DIR"])


PLUGIN_TEST = '''
from hearthglyph.term import Scene, Key

class Hello(Scene):
    def __init__(self):
        self.word = "world"
    def handle(self, ev):
        if isinstance(ev, Key) and ev == "x":
            self.word = "there"
            return True
        return False
    def draw(self, s):
        s.text(0, 0, "hello " + self.word)

def test_screen(pilot, snapshot):
    p = pilot(Hello(), size=(20, 3))
    snapshot(p)
    snapshot("plain text", name="text")

def test_colours(pilot, snapshot):
    snapshot(pilot(Hello(), size=(20, 3)), fmt="svg")
'''


def test_snapshots_create_compare_and_update(pytester):
    pytester.makepyfile(test_ui=PLUGIN_TEST)
    first = pytester.runpytest("-p", "hearthglyph.testing")
    first.assert_outcomes(failed=2)
    first.stdout.fnmatch_lines(["*no snapshot yet*", "*--snapshot-update*"])
    pytester.runpytest("-p", "hearthglyph.testing", "--snapshot-update").assert_outcomes(passed=2)
    snap = pytester.path / "__snapshots__" / "test_ui"
    assert (snap / "test_screen.txt").read_text(encoding="utf-8") == "hello world\n"
    assert (snap / "test_screen-text.txt").read_text(encoding="utf-8") == "plain text\n"
    assert (snap / "test_colours.svg").read_text(encoding="utf-8").startswith("<svg")
    pytester.runpytest("-p", "hearthglyph.testing").assert_outcomes(passed=2)
    pytester.makepyfile(test_ui=PLUGIN_TEST.replace('snapshot(p)\n', 'p.press("x")\n    snapshot(p)\n'))
    changed = pytester.runpytest("-p", "hearthglyph.testing")
    changed.assert_outcomes(failed=1, passed=1)
    changed.stdout.fnmatch_lines(["*doesn't match the snapshot*", "*-hello world*", "*+hello there*"])
