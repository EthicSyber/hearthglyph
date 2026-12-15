"""Screens that shouldn't change by accident, checked with the snapshot fixture.

After an intended change: ``pytest tests/test_snapshots.py --snapshot-update`` and commit the
updated files in ``tests/__snapshots__/``.
"""
import importlib.util
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def example(name):
    spec = importlib.util.spec_from_file_location(f"snap_{name}", EXAMPLES / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_counter(pilot, snapshot):
    p = pilot(example("t01_counter").make_scene(), size=(50, 11))
    p.press("+", "+", "+", "-")
    snapshot(p)


def test_realm_start_screen(pilot, snapshot):
    from hearthglyph.realm.ui import RealmStartScene
    snapshot(pilot(RealmStartScene(seed=7), size=(80, 20)))


def test_pause_menu(pilot, snapshot):
    from hearthglyph.realm.ui import Adventure, ExploreScene
    p = pilot(ExploreScene(Adventure(7)), size=(90, 26))
    p.press("v", "escape")                         # classic map: plain text that's easy to read in a diff
    snapshot(p)


def test_markdown_rendering(pilot, snapshot):
    from hearthglyph.term import Markdown, Scene

    class Doc(Scene):
        def __init__(self):
            self.md = Markdown((Path(__file__).resolve().parent.parent / "docs" / "tutorials" / "13-notes.md")
                               .read_text("utf-8").split("## Unsaved changes")[0])

        def draw(self, s):
            self.md.draw(s)
    p = pilot(Doc(), size=(72, 40))
    snapshot(p)
    p.press("pagedown")
    snapshot(p, name="page2")
