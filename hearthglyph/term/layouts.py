"""Remembering how someone left an app: split sizes, the chosen tab, a table's sort, a log's
filter, which columns were hidden, plus any small values of your own.

    layouts = Layouts.for_app("my-tool").attach(app)      # saved when the app closes
    layouts.remember("main split", self.split)
    layouts.remember("results", self.table)
    layouts["last folder"] = str(folder)

Any widget with ``layout_state()`` (returning a JSON-friendly dict) and ``restore_layout(state)``
can be remembered: :class:`SplitPane`, :class:`Tabs`, :class:`Table`, :class:`LogViewer`,
:class:`RecordView` and :class:`DiffView` have them, and your own widgets can too.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator

from ..errors import HearthTypeError, HearthValueError, StorageError

__all__ = ["Layouts"]


class Layouts:
    """A small JSON file of widget layouts and values.

    :param path: where it's kept (None: kept in memory only)

    A file that can't be read is set aside (noted in :attr:`problems`) and the app starts with its
    usual layout; one bad entry never stops the rest from being restored.
    """

    def __init__(self, path: "str | os.PathLike[str] | None" = None):
        self.path = Path(path) if path is not None else None
        self.data: dict[str, Any] = {}
        self.widgets: dict[str, Any] = {}
        self.problems: list[str] = []
        if self.path is not None and self.path.exists():
            try:
                loaded = json.loads(self.path.read_text("utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("not an object")
                self.data = loaded
            except (OSError, ValueError) as e:
                self.problems.append(f"couldn't read {self.path.name} ({e}); starting with the usual layout")

    @classmethod
    def for_app(cls, app_name: str, file: str = "layout.json") -> "Layouts":
        """Layouts kept in the app's config folder."""
        from .store import config_dir
        return cls(config_dir(app_name) / file)

    def attach(self, app: Any) -> "Layouts":
        """Save when ``app`` closes. Returns itself, for chaining."""
        app.on_close(self.save_quietly)
        return self

    # ------------------------------------------------------------ widgets
    def remember(self, name: str, widget: Any) -> Any:
        """Restore ``widget``'s saved layout (if there is one) and remember it from now on.
        Returns the widget.

        :raises HearthTypeError: if the widget has no ``layout_state``/``restore_layout``
        """
        if not (callable(getattr(widget, "layout_state", None)) and callable(getattr(widget, "restore_layout", None))):
            raise HearthTypeError(f"a {type(widget).__name__} has no layout to remember", value=widget,
                                  hint="give it layout_state() and restore_layout(state) methods")
        self.widgets[name] = widget
        state = self.data.get("widgets", {}).get(name)
        if isinstance(state, dict):
            try:
                widget.restore_layout(state)
            except Exception as e:                    # noqa: BLE001 - a stale layout mustn't stop the app
                self.problems.append(f"couldn't restore {name}: {e}")
        return widget

    def forget(self, name: str) -> None:
        """Stop remembering a widget and drop what was saved for it."""
        self.widgets.pop(name, None)
        self.data.get("widgets", {}).pop(name, None)

    # ------------------------------------------------------------ values
    def __getitem__(self, key: str) -> Any:
        return self.data.get("values", {})[key]

    def get(self, key: str, default: Any = None) -> Any:
        """A value of your own, or ``default``."""
        return self.data.get("values", {}).get(key, default)

    def __setitem__(self, key: str, value: Any) -> None:
        try:
            json.dumps(value)
        except (TypeError, ValueError) as e:
            raise HearthValueError(f"{key!r} can't be saved: {e}", value=value,
                                   hint="use numbers, text, lists and dicts") from e
        self.data.setdefault("values", {})[key] = value

    def __contains__(self, key: object) -> bool:
        return key in self.data.get("values", {})

    def __iter__(self) -> Iterator[str]:
        return iter(self.data.get("values", {}))

    # ------------------------------------------------------------ saving
    def collect(self) -> dict[str, Any]:
        """Everything as it is now (what :meth:`save` writes)."""
        widgets = dict(self.data.get("widgets", {}))
        for name, w in self.widgets.items():
            try:
                state = w.layout_state()
                json.dumps(state)
                widgets[name] = state
            except Exception as e:                    # noqa: BLE001
                self.problems.append(f"couldn't save {name}: {e}")
        out = {"version": 1, "widgets": widgets}
        if self.data.get("values"):
            out["values"] = self.data["values"]
        self.data = out
        return out

    def save(self) -> None:
        """Write the file now.

        :raises StorageError: if it can't be written
        :raises HearthValueError: if there's no path
        """
        if self.path is None:
            raise HearthValueError("these layouts have no file", hint="pass a path, or use Layouts.for_app")
        from .store import atomic_write
        data = self.collect()
        try:
            atomic_write(self.path, json.dumps(data, indent=2, sort_keys=True) + "\n")
        except OSError as e:
            raise StorageError(f"couldn't save the layout to {self.path}", cause=e, hint=str(e)) from e

    def save_quietly(self) -> bool:
        """:meth:`save`, noting a failure in :attr:`problems` instead of raising."""
        if self.path is None:
            self.collect()
            return False
        try:
            self.save()
            return True
        except StorageError as e:
            self.problems.append(str(e))
            return False

    def __repr__(self) -> str:
        return f"Layouts({len(self.widgets)} widgets{', ' + str(self.path) if self.path else ''})"
