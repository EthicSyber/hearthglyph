"""Undo and redo for anything: a stack of reversible changes.

Record a change as a pair of functions, one that does it and one that takes it back::

    history = History(limit=200)
    history.do("paint tile", lambda: grid.set(x, y, "wall"), lambda: grid.set(x, y, old))
    history.undo()      # takes it back
    history.redo()      # does it again

Several changes can be grouped so one undo takes them all back (a brush stroke, a paste)::

    with history.group("fill room"):
        for x, y in cells:
            history.do("paint", ..., ...)

``on_change`` is called after every change to the history, so a title bar can show "*" for
unsaved work: :attr:`History.dirty` is True whenever the state differs from the last
:meth:`History.mark_saved`.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from ..errors import HearthTypeError, HearthValueError, StateError


@dataclass
class Change:
    """One reversible change (or a group of them)."""
    label: str
    redo_fn: Callable[[], Any] | None = None
    undo_fn: Callable[[], Any] | None = None
    parts: list["Change"] = field(default_factory=list)

    def apply(self) -> None:
        """Do the change (every part, in order)."""
        if self.redo_fn:
            self.redo_fn()
        for p in self.parts:
            p.apply()

    def revert(self) -> None:
        """Take the change back (every part, in reverse)."""
        for p in reversed(self.parts):
            p.revert()
        if self.undo_fn:
            self.undo_fn()


class History:
    """An undo/redo stack.

    :param limit: the most changes kept (the oldest are dropped first); ``None`` for no limit
    :param on_change: called with the history after anything changes
    """

    def __init__(self, limit: int | None = 100, on_change: Callable[["History"], Any] | None = None):
        if limit is not None and (not isinstance(limit, int) or limit < 1):
            raise HearthValueError("limit must be a positive whole number or None", value=limit)
        self.limit, self.on_change = limit, on_change
        self._done: list[Change] = []
        self._undone: list[Change] = []
        self._groups: list[Change] = []
        self._saved_at: int | None = 0          # position of the last save (None: unreachable)
        self._pos = 0                           # how many changes deep we are since creation
        self._busy = False

    # --------------------------------------------------------------- record
    def do(self, label: str, redo: Callable[[], Any], undo: Callable[[], Any]) -> Any:
        """Do a change now and record it. Returns whatever ``redo`` returns."""
        if not callable(redo) or not callable(undo):
            raise HearthTypeError("do() needs two functions: one to do the change, one to undo it")
        result = redo()
        self.record(label, redo, undo)
        return result

    def record(self, label: str, redo: Callable[[], Any], undo: Callable[[], Any]) -> None:
        """Record a change that has already been made."""
        if self._busy:
            return                              # changes made while undoing aren't new history
        ch = Change(str(label), redo, undo)
        if self._groups:
            self._groups[-1].parts.append(ch)
            return
        self._push(ch)

    def _push(self, ch: Change) -> None:
        self._done.append(ch)
        if self._undone:
            self._undone.clear()
            if self._saved_at is not None and self._saved_at > self._pos:
                self._saved_at = None           # the saved state can't be reached any more
        self._pos += 1
        if self.limit is not None and len(self._done) > self.limit:
            self._done.pop(0)
        self._changed()

    @contextmanager
    def group(self, label: str) -> Iterator[None]:
        """Changes made inside become one entry. If the block raises, they're all undone."""
        g = Change(str(label))
        self._groups.append(g)
        try:
            yield
        except BaseException:
            self._groups.pop()
            self._busy = True
            try:
                g.revert()
            finally:
                self._busy = False
            raise
        self._groups.pop()
        if not g.parts:
            return
        if self._groups:
            self._groups[-1].parts.append(g)
        else:
            self._push(g)

    # ----------------------------------------------------------- undo/redo
    @property
    def can_undo(self) -> bool:
        """True if there's something to undo."""
        return bool(self._done)

    @property
    def can_redo(self) -> bool:
        """True if there's something to redo."""
        return bool(self._undone)

    @property
    def undo_label(self) -> str | None:
        """What :meth:`undo` would take back, e.g. for a menu item "Undo paint"."""
        return self._done[-1].label if self._done else None

    @property
    def redo_label(self) -> str | None:
        """What :meth:`redo` would do again."""
        return self._undone[-1].label if self._undone else None

    def undo(self) -> str | None:
        """Take back the last change; returns its label (``None`` if there was nothing)."""
        if self._groups:
            raise StateError("can't undo inside a group")
        if not self._done:
            return None
        ch = self._done.pop()
        self._busy = True
        try:
            ch.revert()
        finally:
            self._busy = False
        self._undone.append(ch)
        self._pos -= 1
        self._changed()
        return ch.label

    def redo(self) -> str | None:
        """Do the last undone change again; returns its label (``None`` if there was nothing)."""
        if self._groups:
            raise StateError("can't redo inside a group")
        if not self._undone:
            return None
        ch = self._undone.pop()
        self._busy = True
        try:
            ch.apply()
        finally:
            self._busy = False
        self._done.append(ch)
        self._pos += 1
        self._changed()
        return ch.label

    def clear(self) -> None:
        """Forget everything (the current state counts as saved)."""
        self._done.clear()
        self._undone.clear()
        self._pos = 0
        self._saved_at = 0
        self._changed()

    # ---------------------------------------------------------------- saving
    def mark_saved(self) -> None:
        """Note that the current state has been saved."""
        self._saved_at = self._pos
        self._changed()

    @property
    def dirty(self) -> bool:
        """True if there are changes since the last :meth:`mark_saved`."""
        return self._saved_at != self._pos

    def __len__(self) -> int:
        return len(self._done)

    def _changed(self) -> None:
        if self.on_change:
            self.on_change(self)


__all__ = ["History", "Change"]
