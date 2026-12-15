"""Recording apps: to an asciicast (``.cast``, no dependencies) or an animated GIF (``.gif``, Pillow).

Record any app while you use it::

    app = App(MyScene())
    app.record("demo.gif")          # or "demo.cast"
    app.run()                       # saved when the app ends

or from the command line, for any hearthglyph program or your own script::

    hearthglyph showcase --record demo.gif
    hearthglyph record-script my_app.py --record demo.cast      # (see hearthglyph --help)

or with a script of keys and no terminal at all, which is how the GIFs in the docs are made::

    record_script(MyScene(), "demo.gif", "ctrl+p type:reader wait:1 enter wait:2", size=(100, 30))

``.cast`` files play back in any terminal with ``hearthglyph play demo.cast`` (or asciinema,
and on asciinema.org). Frames are captured on the app's own clock, so a recording made headless
plays at the speed it would have run live.
"""
from __future__ import annotations

import io
import json
import shlex
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from ..errors import HearthValueError, StateError
from .buffer import Buffer, Screen
from .store import atomic_write

if TYPE_CHECKING:
    from .app import App, Scene

FORMATS = (".cast", ".gif")


@dataclass
class Frame:
    """One captured screen."""
    t: float
    width: int
    height: int
    chars: list
    styles: list


class Recorder:
    """Captures an app's frames; :meth:`save` writes them out. Made by :meth:`App.record`.

    :param fps: at most this many frames per second are kept (identical frames are merged)
    :param max_seconds: stop capturing after this long, to keep memory bounded
    """

    def __init__(self, path: "str | Path", fps: int = 15, max_seconds: float = 600.0, title: str | None = None):
        path = Path(path).expanduser()
        if path.suffix.lower() not in FORMATS:
            raise HearthValueError(f"can't record to {path.name!r}", hint="use a .cast or .gif file name",
                                   value=str(path))
        if not isinstance(fps, int) or not 1 <= fps <= 60:
            raise HearthValueError("record fps must be a whole number from 1 to 60", value=fps)
        if path.suffix.lower() == ".gif":
            from .gif import _pil
            _pil()                                       # fail now, not after a long session
        self.path, self.fps, self.max_seconds, self.title = path, fps, max_seconds, title
        self.frames: list[Frame] = []
        self.start: float | None = None
        self.stopped = False
        self.saved: Path | None = None

    @property
    def duration(self) -> float:
        """Seconds recorded so far."""
        return self.frames[-1].t if self.frames else 0.0

    def capture(self, app: "App", now: float | None = None) -> None:
        """Keep the current screen (called by the app after each frame it draws)."""
        if self.stopped or app.screen is None:
            return
        if now is None:
            now = app.time
        if self.start is None:
            self.start = now
        t = now - self.start
        if t > self.max_seconds:
            self.stopped = True
            return
        buf = app.screen.front
        if self.frames:
            last = self.frames[-1]
            if (last.width, last.height) == (buf.width, buf.height) and last.chars == buf.chars \
                    and last.styles == buf.styles:
                return                                  # nothing changed: the last frame just lasts longer
            if t - last.t < 0.999 / self.fps and len(self.frames) > 1:
                # too soon for a new frame: the pending one shows the newest picture instead
                self.frames[-1] = Frame(last.t, buf.width, buf.height, list(buf.chars), list(buf.styles))
                return
        self.frames.append(Frame(t, buf.width, buf.height, list(buf.chars), list(buf.styles)))

    def save(self, end: float | None = None) -> Path:
        """Write the recording (the format comes from the file name). Returns the path."""
        if not self.frames:
            raise StateError("nothing was recorded", hint="the app has to draw at least one frame")
        end = max(self.duration + 1.0 / self.fps, end or 0.0)
        if self.path.suffix.lower() == ".cast":
            self.saved = atomic_write(self.path, to_cast(self.frames, end, self.title))
        else:
            self.saved = self._save_gif(end)
        return self.saved

    def _save_gif(self, end: float) -> Path:
        from .gif import Painter, save_gif
        w = max(f.width for f in self.frames)
        h = max(f.height for f in self.frames)
        painter = Painter(w, h, self.title)
        images, durations = [], []
        for i, f in enumerate(self.frames):
            nxt = self.frames[i + 1].t if i + 1 < len(self.frames) else end
            images.append(painter.paint(_buffer(f)))
            durations.append(max(0.02, nxt - f.t))
        return save_gif(images, self.path, durations)


def _buffer(f: Frame) -> Buffer:
    b = Buffer(f.width, f.height)
    b.chars[:] = f.chars
    b.styles[:] = f.styles
    return b


class _Sink:
    """A minimal terminal for :class:`Screen` to write into."""

    def __init__(self, width: int, height: int, depth: int = 1 << 24):
        self.stream = io.StringIO()
        self.size = (width, height)
        self.depth = depth
        self.sync = False

    def write(self, text: str) -> None:
        self.stream.write(text)

    def flush(self) -> None:
        pass


def to_cast(frames: list[Frame], end: float | None = None, title: str | None = None) -> str:
    """Frames as an asciicast v2 recording: only what changed is written for each frame."""
    if not frames:
        raise StateError("nothing to save")
    w = max(f.width for f in frames)
    h = max(f.height for f in frames)
    header = {"version": 2, "width": w, "height": h, "timestamp": int(time.time()),
              "env": {"TERM": "xterm-256color"}}
    if title:
        header["title"] = title
    lines = [json.dumps(header)]
    sink = _Sink(frames[0].width, frames[0].height)
    screen = Screen(sink)                       # its diffing renderer, writing to a string
    for f in frames:
        if (screen.back.width, screen.back.height) != (f.width, f.height):
            sink.size = (f.width, f.height)
            screen.resize(f.width, f.height)
        screen.back.chars[:] = f.chars
        screen.back.styles[:] = f.styles
        start = sink.stream.tell()
        screen.render()
        out = sink.stream.getvalue()[start:]
        if out:
            lines.append(json.dumps([round(f.t, 4), "o", out]))
    if end is not None and end > frames[-1].t:
        lines.append(json.dumps([round(end, 4), "o", ""]))
    return "\n".join(lines) + "\n"


# ============================================================= scripted recording
Step = tuple[str, object]


NAMED_KEYS = frozenset(["enter", "escape", "tab", "backspace", "delete", "insert", "home", "end", "pageup",
                        "pagedown", "up", "down", "left", "right", "space"] + [f"f{i}" for i in range(1, 25)])


def _check_key(tok: str) -> None:
    from difflib import get_close_matches
    from ..errors import KeySpecError
    from .keys import Key
    key = Key.parse(tok)
    if len(key.name) > 1 and key.name not in NAMED_KEYS:
        close = get_close_matches(key.name, NAMED_KEYS, 1)
        raise KeySpecError(f"unknown key {tok!r} in the script",
                           hint=f"did you mean {close[0]!r}?" if close else "use type:TEXT to type words", value=tok)


def parse_script(script: "str | Iterable[str]") -> list[Step]:
    """Parse a key script into steps.

    Tokens are separated by spaces (quotes group, as in a shell):

    * a key spec: ``enter``, ``ctrl+p``, ``q``, ``space``
    * ``wait:1.5``: let time pass, in seconds
    * ``type:hello`` or ``type:"hello world"``: type text, a key per character

    Keys are spaced 0.08 s apart unless a ``wait`` says otherwise.
    """
    tokens = shlex.split(script) if isinstance(script, str) else list(script)
    steps: list[Step] = []
    for tok in tokens:
        if tok.startswith("wait:"):
            try:
                secs = float(tok[5:])
            except ValueError:
                raise HearthValueError(f"bad wait {tok!r}", hint="e.g. wait:1.5") from None
            if not 0 <= secs <= 3600:
                raise HearthValueError(f"wait must be 0 to 3600 seconds: {tok!r}")
            steps.append(("wait", secs))
        elif tok.startswith("type:"):
            for ch in tok[5:]:
                steps.append(("key", "space" if ch == " " else ch))
        elif tok:
            _check_key(tok)                             # typos fail now, before anything runs
            steps.append(("key", tok))
    return steps


def record_script(scene: "Scene", path: "str | Path", script: "str | Iterable[str]" = "wait:3",
                  size: tuple[int, int] = (100, 30), fps: int = 15, title: str | None = None,
                  key_gap: float = 0.08) -> Path:
    """Run ``scene`` headless through ``script`` (see :func:`parse_script`) and save a recording.

    No terminal is needed, and everything is reproducible: the same scene and script make the
    same file.
    """
    from .app import App
    steps = parse_script(script)
    app = App(scene, headless=size, fps=max(fps, 15))
    rec = app.record(path, fps=fps, title=title)
    dt = 1.0 / fps
    app.step(dt=dt)
    for kind, val in steps:
        if not app.stack:
            break
        if kind == "wait":
            for _ in range(max(1, round(float(val) / dt))):
                app.step(dt=dt)
                if not app.stack:
                    break
        else:
            app.feed(str(val))
            for _ in range(max(1, round(key_gap / dt))):
                app.step(dt=dt)
    app.step(dt=dt)
    return app.stop_recording() or rec.path


# ===================================================================== playback
def play(path: "str | Path", speed: float = 1.0, out=None, max_idle: float = 2.0) -> None:
    """Play an asciicast file to the terminal (or ``out``), at ``speed``× with idle gaps capped."""
    path = Path(path).expanduser()
    if speed <= 0:
        raise HearthValueError("speed must be positive", value=speed)
    try:
        lines = path.read_text("utf-8").splitlines()
    except OSError as e:
        from ..errors import StorageError
        raise StorageError(f"couldn't read {path}", cause=e) from e
    try:
        header = json.loads(lines[0])
        if not isinstance(header, dict) or header.get("version") not in (2,):
            raise ValueError("not an asciicast v2 file")
        events = [json.loads(line) for line in lines[1:] if line.strip()]
    except (ValueError, IndexError) as e:
        from ..errors import CorruptSaveError
        raise CorruptSaveError(f"{path.name} isn't an asciicast v2 recording", cause=e) from e
    out = out or sys.stdout
    from . import ansi
    out.write(ansi.CURSOR_HIDE + ansi.RESET + ansi.CLEAR)
    last = 0.0
    try:
        for ev in events:
            if not (isinstance(ev, list) and len(ev) == 3 and ev[1] == "o"):
                continue
            t = float(ev[0])
            gap = min(max_idle, max(0.0, t - last)) / speed
            last = t
            if gap and out is sys.stdout:
                time.sleep(gap)
            out.write(ev[2])
            out.flush()
    except KeyboardInterrupt:
        pass
    finally:
        out.write(ansi.RESET + ansi.CURSOR_SHOW + "\n")
        out.flush()


__all__ = ["Recorder", "Frame", "record_script", "parse_script", "to_cast", "play", "FORMATS"]
