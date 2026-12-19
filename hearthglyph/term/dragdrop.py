"""Drag and drop between widgets, and files dropped on the terminal from the desktop.

A :class:`DragDrop` sits in front of a scene's widgets. A widget takes part by having some of
these methods (duck typing, no base class needed):

* ``drag_from(x, y)`` gives a :class:`DragData` when a press at that screen cell can start a
  drag (a list's row, a text's selection), or None.
* ``drop_accepts(data)`` says whether it takes that data, and ``drop(data, x, y)`` takes it,
  returning True when it did.
* ``drag_done(data, target)`` is called on the source after a drop on another widget, when
  ``data.effect`` is ``"move"``, so it can let the dragged thing go.
* ``drop_hover`` is set to ``(data, x, y)`` on the widget under the mouse while it would take
  the drop (and back to None), so it can show where the drop will land.

::

    self.dnd = DragDrop([self.todo, self.done, self.notes])

    def handle(self, ev):
        if self.dnd.handle(ev):          # first: once a drag starts it takes the mouse
            return True
        ...

    def draw(self, s):
        ...
        self.dnd.draw(s)                 # last: the dragged thing follows the mouse

A press only starts a drag after the mouse moves (``threshold`` cells across, or a row), so
clicks still reach the widgets. Escape cancels a drag.

Terminals can't hand over a file dragged from the desktop as such: they type or paste its path
instead. :func:`dropped_paths` turns such a paste back into paths.
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import unquote, urlparse

from ..errors import HearthValueError
from .buffer import Surface
from .keys import Key, Mouse

EFFECTS = ("move", "copy")


@dataclass
class DragData:
    """What is being dragged: a ``kind`` (``"text"``, ``"item"``, or your own), its ``value``,
    a short ``label`` to show by the mouse, the ``source`` widget, the ``effect`` a drop on
    another widget has on the source (``"move"`` or ``"copy"``) and ``extra`` details."""
    kind: str
    value: Any
    label: str = ""
    source: Any = None
    effect: str = "move"
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.effect not in EFFECTS:
            raise HearthValueError(f"effect must be one of {', '.join(EFFECTS)}, not {self.effect!r}",
                                   value=self.effect)
        if not self.label:
            self.label = _short(str(self.value))


def _short(text: str, room: int = 24) -> str:
    text = " ".join(text.split())
    return text if len(text) <= room else text[: room - 1] + "…"


class DragDrop:
    """Drags between widgets. ``widgets`` is a list of the widgets taking part, or a function
    giving them (topmost first, for widgets that overlap); ``at(x, y)``, if given, gives the
    widgets that may be under a point instead, for a scene that knows better (the window
    there, say). ``on_drop(data,
    target)`` runs after each drop. ``threshold`` is how many cells across the mouse must move
    before a press becomes a drag (moving to another row always does)."""

    def __init__(self, widgets: "Iterable[Any] | Callable[[], Iterable[Any]]" = (),
                 at: Callable[[int, int], Iterable[Any]] | None = None,
                 on_drop: Callable[[DragData, Any], Any] | None = None, threshold: int = 2):
        if threshold < 1:
            raise HearthValueError("threshold must be at least 1", value=threshold)
        self.widgets = widgets
        self.at = at
        self.on_drop = on_drop
        self.threshold = threshold
        self.data: DragData | None = None
        """What is being dragged (None when nothing is)."""
        self.over: Any = None
        """The widget that would take the drop now, or None."""
        self.x = self.y = 0
        self._pending: tuple[Any, DragData, int, int] | None = None

    @property
    def dragging(self) -> bool:
        """True while something is being dragged."""
        return self.data is not None

    def _under(self, x: int, y: int) -> list:
        if self.at is not None:
            ws = self.at(x, y)
        else:
            ws = self.widgets() if callable(self.widgets) else self.widgets
        return [w for w in ws if hasattr(w, "contains") and w.contains(x, y)]

    def _hover(self, target: Any) -> None:
        if self.over is not None and self.over is not target:
            self.over.drop_hover = None
        self.over = target
        if target is not None:
            target.drop_hover = (self.data, self.x, self.y)

    def _target(self, x: int, y: int) -> Any:
        for w in self._under(x, y):
            accepts = getattr(w, "drop_accepts", None)
            if accepts is not None and hasattr(w, "drop") and accepts(self.data):
                return w
            if accepts is not None or hasattr(w, "drag_from"):
                return None                      # the top widget there says no
        return None

    def start(self, data: DragData, x: int = 0, y: int = 0) -> None:
        """Start dragging ``data`` (from the keyboard, say) with the mouse at ``x``, ``y``."""
        self._pending = None
        self.data, self.x, self.y = data, x, y
        started = getattr(data.source, "drag_started", None)
        if started is not None:
            started(data)
        self._hover(self._target(x, y))

    def cancel(self) -> None:
        """Stop dragging without dropping."""
        self._hover(None)
        self.data = None
        self._pending = None

    def drop(self) -> bool:
        """Drop on the widget under the mouse; True when it took it."""
        data, target = self.data, self.over
        self.cancel()
        if data is None or target is None:
            return False
        if not target.drop(data, self.x, self.y):
            return False
        if target is not data.source and data.effect == "move":
            done = getattr(data.source, "drag_done", None)
            if done is not None:
                done(data, target)
        if self.on_drop is not None:
            self.on_drop(data, target)
        return True

    def handle(self, ev: Any) -> bool:
        """Watch the mouse; True when the event was used by a drag (don't pass it on)."""
        if isinstance(ev, Key):
            if self.dragging and ev == "escape":
                self.cancel()
                return True
            return False
        if not isinstance(ev, Mouse):
            return False
        if self.dragging:
            if ev.action in ("drag", "move"):
                self.x, self.y = ev.x, ev.y
                self._hover(self._target(ev.x, ev.y))
                return True
            if ev.action == "release":
                self.x, self.y = ev.x, ev.y
                self._hover(self._target(ev.x, ev.y))
                self.drop()
                return True
            if ev.action == "press":
                self.cancel()                    # another press: the drag was lost somehow
            return False
        if ev.action == "press":
            self._pending = None
            if ev.button == "left" and not ev.mods:
                for w in self._under(ev.x, ev.y):
                    begin = getattr(w, "drag_from", None)
                    data = begin(ev.x, ev.y) if begin is not None else None
                    if data is not None:
                        if data.source is None:
                            data.source = w
                        self._pending = (w, data, ev.x, ev.y)
                    break
            return False                         # the press still reaches the widget
        if ev.action == "drag" and self._pending is not None:
            w, data, sx, sy = self._pending
            if abs(ev.x - sx) >= self.threshold or ev.y != sy:
                self.start(data, ev.x, ev.y)
                return True
            return False
        if ev.action == "release":
            self._pending = None
        return False

    def draw(self, s: Surface) -> None:
        """Draw the dragged thing by the mouse (call last)."""
        if self.data is None:
            return
        from .theme import current
        th = current()
        text = f" {'↳' if self.over is not None else '⊘'} {self.data.label} "
        lx, ly = s.to_local(self.x, self.y)
        x = max(0, min(lx + 2, s.width - len(text)))
        y = ly + 1 if ly + 1 < s.height else max(0, ly - 1)
        s.text(x, y, text, th.highlight if self.over is not None else th.highlight_dim)


# ------------------------------------------------------------------ files
def dropped_paths(text: str, windows: bool | None = None, must_exist: bool = True) -> list[Path] | None:
    """The paths in text a terminal typed or pasted when files were dropped on it, or None when
    the text isn't (only) that.

    Handles shell-escaped paths (``/Users/me/My\\ Notes.txt``, as Apple Terminal and iTerm2
    give them), quoted ones (``'/tmp/a b.txt'``, or ``"C:\\a b.txt"`` on Windows), ``file://``
    URLs and ``~``. Every path must be absolute and, unless ``must_exist`` is False, exist.
    ``windows`` picks Windows quoting (the default follows the system)."""
    text = text.strip()
    if not text:
        return None
    windows = os.name == "nt" if windows is None else windows
    try:
        if windows:
            parts = [p[1:-1] if len(p) > 1 and p[0] == p[-1] == '"' else p
                     for p in shlex.split(text.replace("\n", " "), posix=False)]
        else:
            parts = shlex.split(text.replace("\n", " "), posix=True)
    except ValueError:
        return None
    if not parts:
        return None
    paths = []
    for p in parts:
        if p.startswith("file://"):
            u = urlparse(p)
            p = unquote(u.path)
            if windows and len(p) > 2 and p[0] == "/" and p[2] == ":":
                p = p[1:]
        p = os.path.expanduser(p)
        absolute = (len(p) > 2 and p[1] == ":" and p[2] in "\\/") or p.startswith("\\\\") if windows \
            else p.startswith("/")
        if not absolute:
            return None
        path = Path(p)
        if must_exist and not path.exists():
            return None
        paths.append(path)
    return paths


__all__ = ["DragData", "DragDrop", "EFFECTS", "dropped_paths"]
