"""Look at any file with the right viewer: ``hearthglyph view FILE`` (or :func:`view`).

* CSV and TSV, and JSON lists of objects: a table with filters and summaries
* other JSON: a tree to explore
* logs (web server, syslog, JSON Lines, ``key=value``): records in columns; other text logs:
  coloured lines that can follow the file as it grows
* Markdown: formatted; code and other text: highlighted, with line numbers
* PNG and GIF images: image (zoom, pan, animation), hex
* anything else binary: hex
* two files: what changed between them

``v`` switches to another way of looking at the same file (a JSON list as a table or a tree,
a log as columns or lines, anything as hex).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthValueError, StorageError
from .app import App, Scene
from .buffer import Surface
from .keys import Key
from .theme import current as _theme
from .width import display_width, truncate

__all__ = ["ViewScene", "views_for", "view", "looks_binary", "DiffScene", "PickAndView"]

TEXT_LIMIT = 64 * 1024 * 1024          # bigger text files are shown as hex rather than read whole
_TABLE_EXT = {".csv", ".tsv", ".tab"}
_JSON_EXT = {".json", ".geojson", ".ipynb"}
_LINES_EXT = {".jsonl", ".ndjson"}
_MD_EXT = {".md", ".markdown"}


def looks_binary(path: Path, sample: int = 8192) -> bool:
    """True if a file looks binary: a NUL byte near the start, or not UTF-8 text."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(sample)
    except OSError as e:
        raise StorageError(f"couldn't read {path}", cause=e, hint=str(e)) from e
    if b"\x00" in head:
        return True
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as e:
        return e.start < len(head) - 4          # a character cut off at the end of the sample is fine
    return False


def _text(path: Path) -> str:
    if path.suffix == ".gz":
        import gzip
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    return path.read_text("utf-8", errors="replace")


# ------------------------------------------------------------------ the viewers
def _records(path: Path, app: Any) -> Any:
    from .widgets import RecordView
    from .widgets.viewers import read_csv
    names, rows = read_csv(path)
    return RecordView(names or ["value"], rows, app=app, title=path.name)


def _json_table(path: Path, app: Any) -> Any:
    from .widgets import RecordView
    from .widgets.viewers import load_json, read_records
    names, rows = read_records(load_json(path))
    return RecordView(names or ["value"], rows, app=app, title=path.name)


def _json_tree(path: Path, app: Any) -> Any:
    from .widgets import JsonView
    from .widgets.viewers import load_json
    return JsonView(load_json(path), name=path.name)


def _log_records(path: Path, app: Any) -> Any:
    from .widgets import RecordView
    return RecordView.from_log(path, app=app)


def _log_lines(path: Path, app: Any) -> Any:
    from .widgets import LogViewer
    lv = LogViewer()
    lv.add_lines(_text(path).splitlines())
    lv.following = False
    lv.top = 0
    return lv


def _markdown(path: Path, app: Any) -> Any:
    from .widgets import Markdown
    return Markdown(_text(path))


def _code(path: Path, app: Any) -> Any:
    from .widgets import CodeView
    return CodeView(_text(path), path=path.name)


def _hex(path: Path, app: Any) -> Any:
    from .widgets import HexView
    return HexView(path)


def _image(path: Path, app: Any) -> Any:
    from .widgets import ImageView
    return ImageView(path)


def views_for(path: "str | os.PathLike[str]") -> list[tuple[str, Callable[[Path, Any], Any]]]:
    """The ways to look at a file, best first: ``[(name, make(path, app) -> widget)]``.

    :raises StorageError: if it can't be read, or is a folder
    """
    p = Path(path).expanduser()
    if p.is_dir():
        raise StorageError(f"{p} is a folder", hint="give a file")
    if not p.exists():
        raise StorageError(f"no such file: {p}")
    name = p.name.lower()
    suffix = Path(name[:-3]).suffix if name.endswith(".gz") else p.suffix.lower()
    from .image import is_image
    if is_image(p):
        return [("image", _image), ("hex", _hex)]
    if (p.suffix != ".gz" and looks_binary(p)) or (p.suffix != ".gz" and p.stat().st_size > TEXT_LIMIT):
        return [("hex", _hex)]
    if suffix in _TABLE_EXT:
        return [("table", _records), ("text", _code), ("hex", _hex)]
    if suffix in _JSON_EXT:
        try:
            from .widgets.viewers import load_json
            data = load_json(p)
        except StorageError:
            return [("text", _code), ("hex", _hex)]
        tabular = isinstance(data, list) and bool(data) and all(isinstance(r, dict) for r in data[:200])
        tree = ("tree", _json_tree)
        return ([("table", _json_table), tree] if tabular else [tree]) + [("text", _code), ("hex", _hex)]
    if suffix in _MD_EXT:
        return [("markdown", _markdown), ("text", _code), ("hex", _hex)]
    if suffix in _LINES_EXT:
        return [("records", _log_records), ("lines", _log_lines), ("hex", _hex)]
    from .widgets import language_for
    if language_for(name) and suffix != ".log":
        return [("code", _code), ("hex", _hex)]
    from .logs import detect_format
    try:
        with open(p, encoding="utf-8", errors="replace") if p.suffix != ".gz" else _gz(p) as fh:
            head = [fh.readline() for _ in range(200)]
    except OSError as e:
        raise StorageError(f"couldn't read {p}", cause=e, hint=str(e)) from e
    if detect_format(head) is not None:
        return [("records", _log_records), ("lines", _log_lines), ("hex", _hex)]
    if suffix == ".log" or p.suffix == ".gz":
        return [("lines", _log_lines), ("text", _code), ("hex", _hex)]
    return [("text", _code), ("lines", _log_lines), ("hex", _hex)]


def _gz(p: Path):
    import gzip
    return gzip.open(p, "rt", encoding="utf-8", errors="replace")


# ------------------------------------------------------------------ the screen
class ViewScene(Scene):
    """One file in its best viewer, with a title bar.

    Keys: ``v`` another way of looking at it, ``F`` follow the file as it grows (lines view),
    ``r`` read it again, ``?`` every key (with ``app.keymap.standard()``), ``q`` quit; the
    viewer's own keys work as usual.
    """

    def __init__(self, path: "str | os.PathLike[str]", kind: str | None = None, follow: bool = False):
        self.path = Path(path).expanduser()
        self.views = views_for(self.path)
        names = [n for n, _ in self.views]
        if kind is not None and kind not in names:
            raise HearthValueError(f"{self.path.name} can't be shown as {kind!r}", hint=f"try: {', '.join(names)}")
        self.index = names.index(kind) if kind else 0
        self.follow_on_start = follow
        self.widget: Any = None
        self.error: str | None = None
        from .keymap import Keymap
        self.keymap = Keymap(name="Viewer")
        self.keymap.add("Another view", self.next_view, "v", group="Viewer", hint="table, tree, text, hex…")
        self.keymap.add("Follow the file", self.toggle_follow, "F", group="Viewer", hint="like tail -f",
                        when=lambda: self.kind == "lines")
        self.keymap.add("Read it again", self.reload, "r", group="Viewer")
        self.keymap.add("Quit", self._quit, "q", group="Viewer")

    @property
    def kind(self) -> str:
        """The current viewer's name (``"table"``, ``"tree"``, ``"hex"``...)."""
        return self.views[self.index][0]

    def on_enter(self) -> None:
        self._open()
        if self.follow_on_start:
            if "lines" in [n for n, _ in self.views]:
                self.index = [n for n, _ in self.views].index("lines")
                self._open()
                self.toggle_follow()

    def _open(self) -> None:
        name, make = self.views[self.index]
        self.error = None
        try:
            self.widget = make(self.path, self.app)
        except Exception as e:                      # noqa: BLE001 - shown, then another view is offered
            self.widget = None
            self.error = f"couldn't show it as {name}: {getattr(e, 'message', e)} (v for another view)"
            return
        self.widget.focused = True
        if hasattr(self.widget, "depth"):
            from .color import TRUECOLOR
            depth = getattr(self.app.term, "depth", TRUECOLOR)
            self.widget.depth = depth if depth < TRUECOLOR else None

    def next_view(self) -> None:
        """Switch to the next way of looking at the file."""
        self._stop_following()
        self.index = (self.index + 1) % len(self.views)
        self._open()

    def reload(self) -> None:
        """Read the file again."""
        self._stop_following()
        self._open()

    def toggle_follow(self) -> None:
        """Start or stop following the file (in the lines view)."""
        w = self.widget
        if self.kind != "lines" or w is None:
            return
        if w.follower is not None:
            self._stop_following()
            self.app.toast("stopped following")
        else:
            w.follow(self.app, self.path, from_end=True)
            w.to_end()
            self.app.toast("following")

    def _stop_following(self) -> None:
        f = getattr(self.widget, "follower", None)
        if f is not None:
            f.stop()
            self.widget.follower = None

    def _quit(self) -> None:
        self._stop_following()
        if len(self.app.stack) > 1:
            self.app.pop(self)
        else:
            self.app.quit()

    @property
    def animated(self) -> bool:
        """Redraw every tick while the viewer is playing something (an animated GIF)."""
        return bool(getattr(self.widget, "playing", False))

    def update(self, dt: float) -> None:
        upd = getattr(self.widget, "update", None)
        if callable(upd):
            upd(dt)

    def handle(self, ev) -> bool:
        if self.widget is not None and self.widget.handle(ev):
            return True
        if isinstance(ev, Key) and ev == "escape" and not getattr(self.widget, "editing", False):
            self._quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        th = _theme()
        W = s.width
        names = [n for n, _ in self.views]
        left = f" {self.path.name} "
        x = s.text(0, 0, truncate(left, W), th.highlight)
        tabs = "  ".join(f"[{n}]" if n == self.kind else n for n in names)
        x = s.text(x + 1, 0, truncate(tabs, max(0, W - x - 1)), th.muted)
        if getattr(self.widget, "follower", None) is not None:
            s.text(min(W - 12, x + 2), 0, "● following", th.good)
        hint = "v view  ? keys  q quit"
        if x + 4 + display_width(hint) < W:
            s.text(W - display_width(hint) - 1, 0, hint, th.muted)
        body = s.sub(0, 1, W, s.height - 1)
        if self.error:
            body.text(1, 1, truncate(self.error, W - 2), th.bad)
        elif self.widget is not None:
            self.widget.draw(body)


class DiffScene(Scene):
    """Two files compared (JSON files are compared as JSON). ``q`` or esc quits."""

    def __init__(self, old: "str | os.PathLike[str]", new: "str | os.PathLike[str]"):
        from .widgets import DiffView
        a, b = Path(old).expanduser(), Path(new).expanduser()
        for p in (a, b):
            if not p.is_file():
                raise StorageError(f"no such file: {p}")
        self.diff = DiffView(self._load(a), self._load(b), old_name=a.name if a.name != b.name else str(a),
                             new_name=b.name if a.name != b.name else str(b))
        self.diff.focused = True

    @staticmethod
    def _load(p: Path) -> Any:
        if looks_binary(p):
            raise HearthValueError(f"{p.name} isn't text", hint="only text and JSON files can be compared")
        text = _text(p)
        if p.suffix.lower() in _JSON_EXT:
            try:
                return json.loads(text)
            except ValueError:
                pass
        return text

    def handle(self, ev) -> bool:
        if self.diff.handle(ev):
            return True
        if isinstance(ev, Key) and ev in ("q", "escape"):
            self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        self.diff.draw(s)


class PickAndView(Scene):
    """Choose a file, look at it, and come back to choose another; esc in the picker quits."""

    def __init__(self, start: "str | os.PathLike[str] | None" = None):
        self.start = Path(start).expanduser() if start else Path.cwd()
        self.viewing: Path | None = None

    def on_enter(self) -> None:
        self._pick(self.start)

    def _pick(self, where: Path) -> None:
        from .dialogs import FilePicker
        self.app.push(FilePicker(where, "open", on_pick=self._open, on_cancel=self.app.quit, title="View a file"))

    def _open(self, path: Path) -> None:
        try:
            scene = ViewScene(path)
        except (StorageError, HearthValueError) as e:
            self.app.toast(e.message, "bad")
            self._pick(path)
            return
        self.viewing = path
        self.app.push(scene)

    def on_resume(self) -> None:
        if self.viewing is not None:                 # back from a file: choose the next one
            where, self.viewing = self.viewing, None
            self._pick(where)

    def draw(self, s: Surface) -> None:
        s.text(1, 0, "hearthglyph view", _theme().muted)


def view(*paths: "str | os.PathLike[str]", kind: str | None = None, follow: bool = False, **app_options: Any) -> None:
    """Open one file in its viewer, or compare two; with no file (or a folder), choose one.
    Runs until quit.

    :param kind: which viewer to start with (see :func:`views_for`)
    :param follow: follow a log file as it grows
    """
    if len(paths) == 2:
        scene: Scene = DiffScene(*paths)
        title = f"{Path(paths[0]).name} ↔ {Path(paths[1]).name}"
    elif len(paths) == 1:
        if Path(paths[0]).expanduser().is_dir():
            scene, title = PickAndView(paths[0]), "view"
        else:
            scene = ViewScene(paths[0], kind, follow)
            title = Path(paths[0]).name
    elif not paths:
        scene, title = PickAndView(), "view"
    else:
        raise HearthValueError("view takes one file, or two to compare")
    app = App(scene, title=title, **app_options)
    app.keymap.standard()
    app.run()
