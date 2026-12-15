"""Testing hearthglyph apps with pytest: drive them like a person would, and compare snapshots.

This is a pytest plugin. Installing hearthglyph registers it, so these fixtures are ready in
any project's tests:

* ``pilot``: start a scene headless and drive it::

      def test_counter(pilot):
          p = pilot(Counter(), size=(40, 10))
          p.press("+", "+", "+")
          assert "3" in p.screen
          p.click("Reset")                  # clicks wherever that text is on screen

* ``snapshot``: compare the screen with a saved copy::

      def test_menu_looks_right(pilot, snapshot):
          p = pilot(MainMenu())
          snapshot(p)                       # tests/__snapshots__/test_menu/test_menu_looks_right.txt

  The first run fails and says how to create the snapshot: ``pytest --snapshot-update``. After
  that a change shows as a line-by-line diff. Pass ``fmt="svg"`` to keep colours too.

Apps started by ``pilot`` save their data in a temporary folder (``HEARTHGLYPH_DATA_DIR``), so
tests never touch real saves or settings.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any

import pytest

SNAPSHOT_DIR = "__snapshots__"


# ====================================================================== pilot
class Pilot:
    """A headless app you can drive: press keys, type, click, wait, resize, and read the screen.

    Each action advances the app by one frame (``dt``) so the screen is up to date afterwards.
    """

    def __init__(self, scene, size: tuple[int, int] = (80, 24), fps: int = 30, dt: float | None = None):
        from .term import App
        self.app = App(scene, headless=size, fps=fps)
        self.dt = dt if dt is not None else 1.0 / fps
        self.app.step(dt=0)

    # ---------------------------------------------------------- reading
    @property
    def screen(self) -> str:
        """The screen as text."""
        return self.app.snapshot()

    @property
    def lines(self) -> list[str]:
        """The screen as a list of lines (trailing spaces removed)."""
        return [line.rstrip() for line in self.screen.split("\n")]

    def __contains__(self, text: str) -> bool:
        return text in self.screen

    @property
    def scene(self):
        """The scene on top."""
        return self.app.scene

    @property
    def running(self) -> bool:
        """False once the app has quit or closed every scene."""
        return self.app.running and bool(self.app.stack)

    def find(self, text: str) -> tuple[int, int] | None:
        """Where ``text`` first appears on screen, as ``(x, y)`` cells, or None."""
        from .term.width import display_width
        for y, line in enumerate(self.screen.split("\n")):
            i = line.find(text)
            if i >= 0:
                return display_width(line[:i]), y
        return None

    # ---------------------------------------------------------- acting
    def step(self, frames: int = 1) -> "Pilot":
        """Advance ``frames`` frames."""
        self.app.step(dt=self.dt, frames=frames)
        return self

    def press(self, *keys: str) -> "Pilot":
        """Press keys (``"enter"``, ``"ctrl+s"``, ``"q"``…), one frame each."""
        for k in keys:
            self.app.feed(k)
            self.app.step(dt=self.dt)
        return self

    def type(self, text: str) -> "Pilot":
        """Type text, a key per character (spaces included)."""
        return self.press(*("space" if ch == " " else ch for ch in text))

    def wait(self, seconds: float) -> "Pilot":
        """Let ``seconds`` of app time pass (animations, timers, AI turns)."""
        frames = max(1, round(seconds / self.dt)) if self.dt else 1
        self.app.step(dt=self.dt, frames=frames)
        return self

    def wait_for(self, what: "str | Any", timeout: float = 5.0) -> "Pilot":
        """Keep the app running, in real time, until ``what`` is on screen (text) or is true (a
        function): for work done on other threads, like a background scan or a network reply.

        :raises AssertionError: after ``timeout`` seconds (the message shows the screen)
        """
        check = (lambda: what in self.screen) if isinstance(what, str) else what
        if not self.app.wait_until(check, timeout, self.dt):
            label = repr(what) if isinstance(what, str) else "the condition"
            raise AssertionError(f"{label} didn't happen within {timeout:g}s:\n{self.screen}")
        return self

    def click(self, target: "str | tuple[int, int]", button: str = "left") -> "Pilot":
        """Click at ``(x, y)``, or on the first place ``target`` text appears.

        :raises AssertionError: if the text isn't on screen (the message shows the screen)
        """
        from .term import Mouse
        if isinstance(target, str):
            pos = self.find(target)
            if pos is None:
                raise AssertionError(f"{target!r} isn't on screen:\n{self.screen}")
            x, y = pos
        else:
            x, y = target
        self.app.feed(Mouse(x, y, button, "press"), Mouse(x, y, button, "release"))
        self.app.step(dt=self.dt)
        return self

    def scroll(self, target: "str | tuple[int, int]", down: bool = True, times: int = 1) -> "Pilot":
        """Scroll the mouse wheel over a place or some text."""
        from .term import Mouse
        pos = self.find(target) if isinstance(target, str) else target
        if pos is None:
            raise AssertionError(f"{target!r} isn't on screen:\n{self.screen}")
        for _ in range(times):
            self.app.feed(Mouse(pos[0], pos[1], "none", "scroll_down" if down else "scroll_up"))
        self.app.step(dt=self.dt)
        return self

    def paste(self, text: str) -> "Pilot":
        """Paste text, as a terminal does."""
        from .term import Paste
        self.app.feed(Paste(text))
        self.app.step(dt=self.dt)
        return self

    def resize(self, width: int, height: int) -> "Pilot":
        """Resize the window."""
        from .term import Resize
        self.app.feed(Resize(width, height))
        self.app.step(dt=self.dt)
        return self

    def screenshot(self, path: "str | Path", title: str | None = None) -> Path:
        """Save the screen as an SVG image."""
        from .term.store import atomic_write
        return atomic_write(Path(path), self.app.screenshot(title=title))


# =================================================================== snapshots
def _clean(text: str) -> str:
    """Trailing spaces and blank lines at the end are dropped, so snapshot files diff cleanly."""
    return "\n".join(line.rstrip() for line in text.split("\n")).rstrip() + "\n"


def _render(target: Any, fmt: str) -> str:
    from .term import App
    app = target.app if isinstance(target, Pilot) else target if isinstance(target, App) else None
    if fmt == "svg":
        if app is None:
            raise TypeError("an SVG snapshot needs a Pilot or a headless App")
        return app.screenshot()
    if app is not None:
        return _clean(app.snapshot())
    if isinstance(target, str):
        return _clean(target)
    raise TypeError(f"can't snapshot a {type(target).__name__}: pass a Pilot, an App or a string")


class Snapshot:
    """Compares values with files in ``__snapshots__`` beside the test file. Made by the ``snapshot`` fixture."""

    def __init__(self, request: pytest.FixtureRequest, update: bool):
        self.request = request
        self.update = update
        self.used: list[Path] = []
        node = request.node
        self.folder = Path(str(node.fspath)).parent / SNAPSHOT_DIR / Path(str(node.fspath)).stem
        self.base = re.sub(r"[^\w.\-]+", "_", node.name).strip("_")

    def path(self, name: str | None, fmt: str) -> Path:
        """Where a snapshot lives."""
        stem = self.base + ("-" + re.sub(r"[^\w.\-]+", "_", name) if name else "")
        if not name and any(p.stem == stem for p in self.used):
            stem += f"-{len(self.used) + 1}"
        return self.folder / f"{stem}.{'svg' if fmt == 'svg' else 'txt'}"

    def __call__(self, target: Any, name: str | None = None, fmt: str = "text") -> None:
        """Check ``target`` (a Pilot, a headless App, or text) against its snapshot."""
        if fmt not in ("text", "svg"):
            raise ValueError("fmt is 'text' or 'svg'")
        actual = _render(target, fmt)
        path = self.path(name, fmt)
        self.used.append(path)
        rel = _rel(path)
        if self.update:
            if not path.exists() or path.read_text("utf-8") != actual:
                from .term.store import atomic_write
                atomic_write(path, actual)
            return
        if not path.exists():
            pytest.fail(f"no snapshot yet at {rel}\nrun `pytest --snapshot-update` to create it "
                        f"(then check it into version control)", pytrace=False)
        expected = path.read_text("utf-8")
        if expected != actual:
            diff = "".join(difflib.unified_diff(expected.splitlines(True), actual.splitlines(True),
                                                fromfile=f"{rel} (saved)", tofile="screen now", n=2))
            if len(diff) > 6000:
                diff = diff[:6000] + "\n… (diff cut short)\n"
            pytest.fail(f"the screen doesn't match the snapshot {rel}\n{diff}\n"
                        f"if the change is intended, run `pytest --snapshot-update`", pytrace=False)


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(Path.cwd()))
    except ValueError:
        return str(path)


# ====================================================================== plugin
def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("hearthglyph")
    group.addoption("--snapshot-update", action="store_true", default=False,
                    help="hearthglyph: write snapshots instead of comparing them")


@pytest.fixture
def pilot(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """``pilot(scene, size=(80, 24))`` starts ``scene`` headless and returns a :class:`Pilot`."""
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path_factory.mktemp("hearthglyph-data")))
    made: list[Pilot] = []

    def start(scene, size: tuple[int, int] = (80, 24), fps: int = 30, dt: float | None = None) -> Pilot:
        p = Pilot(scene, size, fps, dt)
        made.append(p)
        return p
    yield start


@pytest.fixture
def snapshot(request: pytest.FixtureRequest) -> Snapshot:
    """``snapshot(pilot_or_text, name=None, fmt="text")`` compares with a saved snapshot."""
    return Snapshot(request, request.config.getoption("--snapshot-update", default=False))


def keys(text: str) -> list[str]:
    """Key specs for typing ``text`` (spaces become ``"space"``)."""
    return ["space" if ch == " " else ch for ch in text]


__all__ = ["Pilot", "Snapshot", "pilot", "snapshot", "keys", "SNAPSHOT_DIR"]
