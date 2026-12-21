"""A small editor for lists of records kept as data (monsters, loot): the shared part of the
monster and loot editors.

On the left, the records of the list being edited (``tab`` switches between lists when there
are several); on the right, the chosen record's fields, and a preview the editor draws. Every
change is checked by the editor's ``check`` (a refused change is undone with a note), and can be
undone with ctrl+z.

Keys: ↑↓ choose; → or enter goes into the fields; in the fields ←→ change a number or choice
(shift for ten steps), enter types a value; ``n`` adds a record (a copy of the chosen one),
``x`` removes it, ``[`` ``]`` move it up and down the list; ctrl+s saves; ``q`` leaves. A click chooses a record or a field.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any

from ..errors import HearthglyphException
from ..term import Key, Mouse, Scene, Surface, alert, ask_text, key_hints


@dataclass(frozen=True)
class Field:
    """One field of a record: ``key`` in its dict, shown as ``label``.

    :param kind: ``int``, ``float``, ``text``, ``choice``, ``bool``, ``pair`` (two whole numbers,
        typed as ``2-6``), ``tags`` (words, typed with commas) or ``stats`` (``attack 3, speed -1``,
        or ranges ``fire 2-6``)
    """
    label: str
    key: str
    kind: str = "int"
    step: float = 1
    low: float | None = None
    high: float | None = None
    choices: tuple = ()
    default: Any = None


def show(field: Field, value: Any) -> str:
    if value is None:
        return "—"
    if field.kind == "bool":
        return "yes" if value else "no"
    if field.kind == "pair":
        return f"{value[0]}–{value[1]}"
    if field.kind == "tags":
        return ", ".join(value) or "—"
    if field.kind == "stats":
        parts = []
        for k, v in value.items():
            parts.append(f"{k} {v[0]}–{v[1]}" if isinstance(v, (list, tuple)) else f"{k} {v:+d}")
        return ", ".join(parts) or "—"
    if field.kind == "float":
        return f"{value:g}"
    return str(value)


def parse(field: Field, text: str) -> Any:
    """A typed value for ``field`` (ValueError if it doesn't read)."""
    text = text.strip()
    if field.kind == "int":
        return int(text)
    if field.kind == "float":
        return float(text)
    if field.kind == "bool":
        return text.lower() in ("yes", "y", "true", "1", "on")
    if field.kind == "pair":
        lo, _, hi = text.replace("–", "-").partition("-")
        return [int(lo), int(hi or lo)]
    if field.kind == "tags":
        return [t.strip() for t in text.split(",") if t.strip()]
    if field.kind == "stats":
        out: dict = {}
        for part in text.split(","):
            if not part.strip():
                continue
            name, value = part.strip().rsplit(" ", 1)
            value = value.replace("–", "-")
            if "-" in value[1:]:
                lo, hi = value[0] + value[1:].split("-", 1)[0], value[1:].split("-", 1)[1]
                out[name.strip()] = [int(lo), int(hi)]
            else:
                out[name.strip()] = int(value)
        return out
    if field.kind == "choice" and field.choices and text not in field.choices:
        raise ValueError(f"one of {', '.join(map(str, field.choices))}")
    return text


LIST = 22
"""How wide the list is."""


class DataEditor(Scene):
    """The editor; subclasses give :attr:`lists` (name → list of dicts), :meth:`fields`,
    :meth:`check`, :meth:`save_to`, :meth:`blank` and :meth:`draw_preview`."""
    title = "Data"
    animated = False
    rows = 1

    def __init__(self, lists: dict[str, list[dict]], path: Any = None):
        self.lists = lists
        self.names = list(lists)
        self.which = 0
        self.row = 0
        self.field = 0
        self.pane = "list"
        self.path = path
        self.undo: list[dict] = []
        self._tops = (0, 0)                                       # the first record and field in view
        self.dirty = False

    # ---------------------------------------------------------- for subclasses
    def fields(self, list_name: str) -> list[Field]:
        raise NotImplementedError

    def check(self) -> None:
        """Raise if the data is wrong (a :class:`HearthglyphException` with a message)."""

    def blank(self, list_name: str) -> dict:
        raise NotImplementedError

    def save_to(self, path: Any) -> None:
        raise NotImplementedError

    def draw_preview(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        pass

    def label(self, list_name: str, item: dict) -> str:
        return str(item.get("name") or item.get("key"))

    # ------------------------------------------------------------------ state
    @property
    def items(self) -> list[dict]:
        return self.lists[self.names[self.which]]

    @property
    def item(self) -> dict | None:
        return self.items[self.row] if self.items else None

    def change(self, fn) -> bool:
        """Change the data with ``fn()``; undo it if :meth:`check` refuses."""
        before = copy.deepcopy(self.lists)
        try:
            fn()
            self.check()
        except (HearthglyphException, ValueError, TypeError, KeyError) as e:
            self.lists = before
            self.note(e.describe() if isinstance(e, HearthglyphException) else str(e))
            return False
        self.undo.append(before)
        del self.undo[:-200]
        self.dirty = True
        self.changed()
        return True

    def changed(self) -> None:
        """Called after each change (previews refresh here)."""

    def note(self, text: str) -> None:
        if self.app is not None:
            self.app.toast(text[:90], "warn", 2.5)

    def set_value(self, f: Field, value: Any) -> bool:
        def do():
            if value is None or value == [] or value == {} or (value == "" and f.kind != "text"):
                self.item.pop(f.key, None)
            else:
                self.item[f.key] = value
        return self.change(do)

    def value(self, f: Field) -> Any:
        return self.item.get(f.key, f.default)

    def nudge(self, f: Field, by: int) -> None:
        v = self.value(f)
        if f.kind in ("int", "float"):
            v = (v or 0) + by * f.step
            if f.low is not None:
                v = max(f.low, v)
            if f.high is not None:
                v = min(f.high, v)
            self.set_value(f, int(v) if f.kind == "int" else round(v, 3))
        elif f.kind == "choice" and f.choices:
            i = f.choices.index(v) if v in f.choices else 0
            self.set_value(f, f.choices[(i + by) % len(f.choices)])
        elif f.kind == "bool":
            self.set_value(f, not v)
        elif f.kind == "pair":
            lo, hi = v or [1, 1]
            self.set_value(f, [lo, max(lo, hi + by)])

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self.click(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        fields = self.fields(self.names[self.which])
        if k == "ctrl+s":
            self.save()
        elif k == "ctrl+z":
            if self.undo:
                self.lists = self.undo.pop()
                self.row = min(self.row, max(0, len(self.items) - 1))
                self.changed()
        elif k == "tab" and len(self.names) > 1:
            self.which, self.row, self.field, self.pane = (self.which + 1) % len(self.names), 0, 0, "list"
            self.changed()
        elif k in ("q", "escape"):
            if self.pane == "fields" and k == "escape":
                self.pane = "list"
            else:
                self.leave()
        elif self.pane == "list":
            return self.list_key(k)
        else:
            return self.field_key(k, fields)
        return True

    def click(self, ev: Mouse) -> bool:
        """Choose what's clicked; the wheel goes up and down the list or the fields."""
        if ev.action in ("scroll_up", "scroll_down"):
            k = "down" if ev.action == "scroll_down" else "up"
            return self.list_key(k) if self.pane == "list" else self.field_key(k, self.fields(self.names[self.which]))
        if ev.action != "press" or ev.button != "left" or not 2 <= ev.y < self.rows + 2:
            return False
        if ev.x < LIST + 2:
            i = self._tops[0] + ev.y - 2
            if i < len(self.items):
                self.row, self.pane = i, "list"
                self.changed()
        elif ev.x < LIST + 48 and self.item is not None:
            i = self._tops[1] + ev.y - 2
            if i < len(self.fields(self.names[self.which])):
                self.field, self.pane = i, "fields"
        return True

    def list_key(self, k: str) -> bool:
        n = len(self.items)
        if k in ("up", "down") and n:
            self.row = (self.row + (1 if k == "down" else -1)) % n
            self.changed()
        elif k in ("right", "enter") and n:
            self.pane, self.field = "fields", 0
        elif k == "n":
            fresh = copy.deepcopy(self.item) if self.item else self.blank(self.names[self.which])
            key = fresh.get("key") or fresh.get("name") or "new"
            taken = {i.get("key", i.get("name")) for i in self.items}
            new = f"{key}-copy" if f"{key}-copy" not in taken else f"{key}-{len(self.items)}"
            fresh["key" if "key" in fresh else "name"] = new
            if "name" in fresh and "key" in fresh:
                fresh["name"] = f"{fresh['name']} (copy)"
            if self.change(lambda: self.items.insert(self.row + 1, fresh)):
                self.row += 1
        elif k == "x" and n:
            if self.change(lambda: self.items.pop(self.row)):
                self.row = min(self.row, max(0, len(self.items) - 1))
        elif k in ("[", "]") and n > 1:
            j = self.row + (1 if k == "]" else -1)
            if 0 <= j < n:
                def move():
                    self.items[self.row], self.items[j] = self.items[j], self.items[self.row]
                if self.change(move):
                    self.row = j
        else:
            return self.more_keys(k)
        return True

    def field_key(self, k: str, fields: list[Field]) -> bool:
        if not fields or self.item is None:
            return False
        f = fields[self.field]
        if k in ("up", "down"):
            self.field = (self.field + (1 if k == "down" else -1)) % len(fields)
        elif k in ("left", "right", "shift+left", "shift+right"):
            if k == "left" and f.kind not in ("int", "float", "choice", "bool", "pair"):
                self.pane = "list"
            else:
                self.nudge(f, (10 if "shift" in k else 1) * (1 if "right" in k else -1))
        elif k == "enter":
            ask_text(self.app, f.label, f"{f.kind}", lambda t: self._typed(f, t), value=show(f, self.value(f))
                     if self.value(f) is not None else "")
        else:
            return self.more_keys(k)
        return True

    def more_keys(self, k: str) -> bool:
        """Keys a particular editor adds."""
        return False

    def _typed(self, f: Field, text: str) -> None:
        try:
            value = parse(f, text) if text.strip() or f.kind == "text" else None
        except ValueError as e:
            self.note(f"{f.label}: {e}")
            return
        self.set_value(f, value)

    def save(self) -> None:
        if self.path is None:
            ask_text(self.app, "Save as", "a .json file", lambda t: self._save(t.strip()) if t.strip() else None)
            return
        self._save(self.path)

    def _save(self, path: Any) -> None:
        try:
            self.save_to(path)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.path, self.dirty = path, False
        if self.app is not None:
            self.app.toast("Saved", "good", 1.5)

    def leave(self) -> None:
        if self.app is not None:
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()

    # ------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.text(0, 0, " " * W, "on #10141c")
        tabs = "  ".join(f"[{n}]" if i == self.which else n for i, n in enumerate(self.names))
        mark = " •" if self.dirty else ""
        where = f" · {self.path}" if self.path else ""
        s.text(1, 0, (f"{self.title}{mark}{where}" + (f" · {tabs}" if len(self.names) > 1 else ""))[:W - 2],
               "#c8c0b0 on #10141c")
        lw, self.rows = LIST, max(1, H - 3)
        fields = self.fields(self.names[self.which]) if self.item is not None else []
        top, first = self._tops = tuple(max(0, at - self.rows + 1) for at in (self.row, self.field if fields else 0))
        for i, item in enumerate(self.items[top:top + self.rows]):
            on = i + top == self.row
            style = ("bold #10141c on #ffd27a" if self.pane == "list" else "bold #ffd27a") if on else "#c8c0b0"
            s.text(1, 2 + i, f" {self.label(self.names[self.which], item)}"[:lw].ljust(lw), style)
        if self.item is not None:
            fx = lw + 3
            for i, f in enumerate(fields[first:first + self.rows]):
                on = self.pane == "fields" and i + first == self.field
                s.text(fx, 2 + i, f"{f.label:<12}", "bold #ffd27a" if on else "#a8a090")
                s.text(fx + 13, 2 + i, (show(f, self.value(f)) or "—")[:30], "bold #10141c on #ffd27a" if on else "#f0e0c0")
            px = fx + 45
            if W - px > 20:
                self.draw_preview(s, px, 2, W - px - 1, H - 4)
        key_hints(s, H - 1, self.hints(), 1)

    def hints(self) -> list:
        if self.pane == "list":
            return [("↑↓", "choose"), ("→", "fields"), ("n", "copy"), ("x", "remove"), ("tab", "list"),
                    ("^s", "save"), ("^z", "undo"), ("q", "quit")]
        return [("↑↓", "field"), ("←→", "change"), ("enter", "type"), ("esc", "back"), ("^s", "save"), ("^z", "undo")]


def read_json(path: Any) -> Any:
    from pathlib import Path
    from ..errors import CorruptSaveError, StorageError
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        raise StorageError(f"{Path(path).name} couldn't be read", cause=e) from e
    except ValueError as e:
        raise CorruptSaveError(f"{Path(path).name} isn't JSON: {e}") from None


__all__ = ["DataEditor", "Field", "parse", "read_json", "show"]
