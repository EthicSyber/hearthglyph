"""Menu bars, dropdowns, submenus and right-click menus, built on actions::

    from hearthglyph.term.menubar import Dropdown, Entry, MenuBar, open_context_menu

    self.menubar = MenuBar([
        Dropdown("&File", ["file.new", "file.open", "file.save", "-", "app.quit"]),
        Dropdown("&View", ["view.grid", Dropdown("Zoom", ["view.zoom-1", "view.zoom-2"])]),
    ])

    def draw(self, s):
        self.menubar.draw(s.sub(0, 0, s.width, 1))
        ...

    def handle(self, ev):
        if self.menubar.handle(ev):
            return True
        if isinstance(ev, Mouse) and ev.button == "right" and ev.action == "press":
            open_context_menu(self.app, ["edit.cut", "edit.copy", "edit.paste"], ev.x, ev.y)
            return True

A menu item is an action's id (its label, keys, icon, tick and whether it's enabled all come
from the action, so the menu, the palette and the key help always agree), an :class:`Entry`
for something that isn't an action, a :class:`Dropdown` for a submenu, or ``"-"`` for a line.

Menus open with F10, with a click on their title, or with Alt and the letter after ``&`` in a
title (Apple Terminal sends Alt only with "Use Option as Meta key" ticked, so the others are
always there). Inside: ↑↓ move, → opens a submenu or the next menu, ← goes back, tab and
shift+tab go to the next and previous menu (or up and down a right-click menu), enter runs,
a letter jumps to the item starting with it, esc closes one menu; the mouse highlights as it
moves and a click outside closes them all.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..errors import HearthTypeError, HearthValueError
from .app import Scene
from .buffer import Surface
from .layout import Rect
from .keys import Key, Mouse
from .width import display_width


@dataclass(eq=False)
class Entry:
    """A menu item that isn't a keymap action: a ``label``, what it ``run``\\s, and optionally a
    ``key`` to show, an ``icon``, a ``checked`` state (a function or True/False) and ``enabled``
    (a function or True/False)."""
    label: str
    run: Callable[[], Any]
    key: str = ""
    icon: str = ""
    checked: Any = None
    radio: bool = False
    enabled: Any = True


@dataclass(eq=False)
class Dropdown:
    """A menu: a ``title`` (``&`` before its Alt letter) and its ``items``."""
    title: str
    items: Sequence[Any] = field(default_factory=list)

    @property
    def label(self) -> str:
        """The title without its ``&``."""
        return self.title.replace("&", "", 1)

    @property
    def letter(self) -> str:
        """Its Alt letter (lower case), or the first letter of its title."""
        i = self.title.find("&")
        ch = self.title[i + 1] if 0 <= i < len(self.title) - 1 else (self.label[:1] or " ")
        return ch.lower()


def _call(v: Any) -> Any:
    try:
        return v() if callable(v) else v
    except Exception:                                    # noqa: BLE001 - a broken check: off
        return False


@dataclass
class _Row:
    """One shown row of a menu, worked out fresh each time it's drawn."""
    kind: str                                              # "item", "sub", "line"
    label: str = ""
    key: str = ""
    mark: str = ""
    icon: str = ""
    enabled: bool = True
    run: Callable[[], Any] | None = None
    sub: Dropdown | None = None


def _find(app: Any, owner: Any, id: str) -> Any:
    """Action ``id`` on the scene the menu was opened from, then on the app."""
    from .keymap import Keymap
    for km in (getattr(owner, "keymap", None), getattr(app, "keymap", None)):
        if isinstance(km, Keymap) and id in km:
            return km[id]
    return None


def _rows(app: Any, items: Sequence[Any], owner: Any = None) -> list[_Row]:
    from .keymap import key_label
    rows = []
    for it in items:
        if it == "-":
            rows.append(_Row("line"))
        elif isinstance(it, Dropdown):
            rows.append(_Row("sub", it.label, sub=it))
        elif isinstance(it, Entry):
            on = _call(it.checked)
            mark = "" if it.checked is None else (("●" if on else "○") if it.radio else ("✓" if on else " "))
            rows.append(_Row("item", it.label, it.key, mark, it.icon, bool(_call(it.enabled)), it.run))
        elif isinstance(it, str):
            a = _find(app, owner, it)
            if a is None:                                  # not there in this scene: shown greyed
                rows.append(_Row("item", it, enabled=False))
            else:
                rows.append(_Row("item", a.label, key_label(a.keys[0]) if a.keys else "", a.mark, a.icon,
                                 a.enabled, a.trigger))
        else:
            raise HearthTypeError(f"a menu item is an action id, an Entry, a Dropdown or '-', not "
                                  f"{type(it).__name__}", value=it)
    return rows


def _check(items: Sequence[Any]) -> None:
    for it in items:
        if isinstance(it, Dropdown):
            _check(it.items)
        elif not (it == "-" or isinstance(it, (str, Entry))):
            raise HearthTypeError(f"a menu item is an action id, an Entry, a Dropdown or '-', not "
                                  f"{type(it).__name__}", value=it)


class MenuBar:
    """A row of menus across the top of a scene.

    :param menus: the :class:`Dropdown`\\s, left to right
    :param keys: keys that open the first menu (F10 by default)
    """

    def __init__(self, menus: Sequence[Dropdown], keys: Sequence[str] = ("f10",)):
        menus = list(menus)
        for m in menus:
            if not isinstance(m, Dropdown):
                raise HearthTypeError(f"a menu bar takes Dropdowns, not {type(m).__name__}", value=m)
            _check(m.items)
        if not menus:
            raise HearthValueError("a menu bar needs at least one menu")
        self.menus = menus
        self.keys = tuple(keys)
        self.spans: list[tuple[int, int]] = []             # where each title is, across the bar
        self.where: tuple[int, int] = (0, 0)              # the bar's top left on the screen
        self.open_index: int | None = None
        self.app: Any = None

    def draw(self, s: Surface) -> None:
        """Draw the bar on a one-row surface."""
        from .theme import current
        th = current()
        self.where = (s.rect.x, s.rect.y)
        s.text(0, 0, " " * s.width, th.highlight_dim)
        x = 1
        self.spans = []
        for i, m in enumerate(self.menus):
            label = f" {m.label} "
            style = th.highlight if i == self.open_index else th.highlight_dim
            start = x
            x = s.text(x, 0, label, style)
            k = m.title.find("&")
            if k >= 0 and i != self.open_index:              # the Alt letter underlined
                s.text(start + 1 + k, 0, m.label[k], style + "underline")
            self.spans.append((start, x))

    def at(self, x: int, y: int) -> int | None:
        """Which menu's title is at screen cell ``(x, y)``, if any."""
        bx, by = self.where
        if y != by:
            return None
        for i, (a, b) in enumerate(self.spans):
            if a <= x - bx < b:
                return i
        return None

    def handle(self, ev: Any, app: Any = None) -> bool:
        """Open a menu for F10, Alt+letter or a click on a title; True if it did."""
        app = app or self.app
        if isinstance(ev, Key):
            k = str(ev)
            if k in self.keys:
                return self.open(0, app)
            if k.startswith("alt+") and len(k) == 5:
                for i, m in enumerate(self.menus):
                    if m.letter == k[4]:
                        return self.open(i, app)
            return False
        if isinstance(ev, Mouse) and ev.action == "press" and ev.button == "left":
            i = self.at(ev.x, ev.y)
            if i is not None:
                return self.open(i, app)
        return False

    def open(self, index: int, app: Any = None) -> bool:
        """Open menu ``index`` (as if its title were clicked)."""
        app = app or self.app
        if app is None:
            raise HearthValueError("the menu bar needs the app to open a menu",
                                   hint="pass it: menubar.handle(ev, self.app)")
        self.app = app
        bx, by = self.where
        x = bx + (self.spans[index][0] if index < len(self.spans) else 1)
        app.push(MenuScene(self.menus[index].items, x, by + 1, bar=self, index=index))
        return True


class MenuScene(Scene):
    """Open menus over the scene below: the dropdown from a menu bar or a right-click menu,
    and any submenus opened from it. Closes itself when an item runs or on esc or a click
    outside."""
    opaque = False
    app_keys = False

    def __init__(self, items: Sequence[Any], x: int, y: int, bar: MenuBar | None = None, index: int = 0):
        _check(items)
        self.bar, self.bar_index = bar, index
        self.levels: list[dict] = [{"items": list(items), "x": x, "y": y, "sel": -1, "rect": None, "rows": []}]
        if bar is not None:
            bar.open_index = index
        self.ran: str | None = None
        self.owner: Any = None                             # the scene it was opened from

    def on_enter(self) -> None:
        stack = self.app.stack
        i = stack.index(self) if self in stack else len(stack)
        self.owner = stack[i - 1] if i > 0 else None
        self._rows(self.levels[0])
        self._move(1)                                      # the first item chosen, for the keyboard

    # -------------------------------------------------------------- choosing
    def _rows(self, level: dict) -> list[_Row]:
        level["rows"] = _rows(self.app, level["items"], self.owner)
        return level["rows"]

    def _move(self, by: int) -> None:
        level = self.levels[-1]
        rows = level["rows"] or self._rows(level)
        n = len(rows)
        if not n or all(r.kind == "line" for r in rows):
            return
        i = level["sel"]
        for _ in range(n):
            i = (i + by) % n if i >= 0 else (0 if by > 0 else n - 1)
            if rows[i].kind != "line":
                break
        level["sel"] = i

    def _open_sub(self) -> bool:
        level = self.levels[-1]
        rows = level["rows"]
        i = level["sel"]
        if not (0 <= i < len(rows)) or rows[i].kind != "sub":
            return False
        self.levels.append({"items": list(rows[i].sub.items), "x": None, "y": None, "parent_row": i,
                            "sel": -1, "rect": None, "rows": []})     # placed beside its parent when drawn
        self._move(1)
        return True

    def _choose(self, level_no: int | None = None) -> None:
        level = self.levels[-1 if level_no is None else level_no]
        rows = level["rows"]
        i = level["sel"]
        if not (0 <= i < len(rows)):
            return
        row = rows[i]
        if row.kind == "sub":
            del self.levels[self.levels.index(level) + 1:]
            self._open_sub()
            return
        if row.kind != "item" or not row.enabled or row.run is None:
            return
        self.close()
        self.ran = row.label
        row.run()

    def close(self) -> None:
        """Close every open menu."""
        if self.bar is not None:
            self.bar.open_index = None
        if self.app is not None and self in self.app.stack:
            self.app.pop(self)

    def _switch(self, by: int) -> None:
        bar = self.bar
        if bar is None:
            return
        i = (self.bar_index + by) % len(bar.menus)
        self.close()
        bar.open(i, self.app)

    # -------------------------------------------------------------- input
    def handle(self, ev: Any) -> bool:
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if not isinstance(ev, Key):
            return True
        k = str(ev)
        if k in ("escape", "f10"):
            if len(self.levels) > 1 and k == "escape":
                self.levels.pop()
            else:
                self.close()
        elif k == "down":
            self._move(1)
        elif k == "up":
            self._move(-1)
        elif k in ("tab", "shift+tab"):                    # along the bar; in a right-click menu, down
            step = -1 if k == "shift+tab" else 1
            if self.bar is not None:
                del self.levels[1:]
                self._switch(step)
            else:
                self._move(step)
        elif k == "right":
            if not self._open_sub():
                self._switch(1)
        elif k == "left":
            if len(self.levels) > 1:
                self.levels.pop()
            else:
                self._switch(-1)
        elif k in ("enter", "space"):
            self._choose()
        elif k.startswith("alt+") and self.bar is not None and len(k) == 5:
            for i, m in enumerate(self.bar.menus):
                if m.letter == k[4] and i != self.bar_index:
                    self._switch(i - self.bar_index)
                    break
        elif len(k) == 1 and k.isprintable():
            level = self.levels[-1]
            rows = level["rows"] or self._rows(level)
            for i, r in enumerate(rows):
                if r.kind != "line" and r.label[:1].lower() == k.lower():
                    level["sel"] = i
                    self._choose()
                    break
        return True                                         # menus take every key while open

    def _hit(self, x: int, y: int) -> tuple[int, int] | None:
        for n in range(len(self.levels) - 1, -1, -1):
            r = self.levels[n]["rect"]
            if r is not None and r.x <= x < r.x + r.w and r.y <= y < r.y + r.h:
                i = y - r.y - 1
                rows = self.levels[n]["rows"]
                return (n, i) if 0 <= i < len(rows) else (n, -1)
        return None

    def _mouse(self, ev: Mouse) -> bool:
        hit = self._hit(ev.x, ev.y)
        if ev.action in ("move", "drag"):
            if hit is not None:
                n, i = hit
                del self.levels[n + 1:]
                level = self.levels[n]
                if i >= 0 and level["rows"][i].kind != "line":
                    level["sel"] = i
                    if level["rows"][i].kind == "sub":
                        self._open_sub()
                        self.levels[-1]["sel"] = -1
            elif self.bar is not None:
                j = self.bar.at(ev.x, ev.y)
                if j is not None and j != self.bar_index:   # sliding along the bar switches menus
                    self._switch(j - self.bar_index)
            return True
        if ev.action == "press":
            if hit is not None:
                n, i = hit
                del self.levels[n + 1:]
                if i >= 0:
                    self.levels[n]["sel"] = i
                    self._choose(n)
                return True
            if self.bar is not None:
                j = self.bar.at(ev.x, ev.y)
                if j == self.bar_index:
                    self.close()                           # its own title again: shut it
                    return True
                if j is not None:
                    self._switch(j - self.bar_index)
                    return True
            self.close()                                   # outside: everything shuts
            return True
        return True

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        from .theme import current
        th = current()
        for n, level in enumerate(self.levels):
            rows = self._rows(level)
            if level["x"] is None or n > 0:                    # a submenu: beside its row in the parent
                pr = self.levels[n - 1]["rect"]
                level["x"] = pr.x + pr.w - 1
                level["y"] = pr.y + level["parent_row"]
            has_mark = any(r.mark for r in rows)
            has_icon = any(r.icon for r in rows)
            lead = (2 if has_mark else 0) + (max(display_width(r.icon) for r in rows) + 1 if has_icon else 0)
            label_w = max((display_width(r.label) for r in rows if r.kind != "line"), default=4)
            key_w = max((display_width(r.key) for r in rows), default=0)
            arrow = any(r.kind == "sub" for r in rows)
            inner = 1 + lead + label_w + (2 + key_w if key_w else 0) + (2 if arrow else 0) + 1
            w, h = inner + 2, len(rows) + 2
            x = max(0, min(level["x"], s.width - w))
            y = level["y"]
            if y + h > s.height:                           # no room below: go up
                y = max(0, s.height - h)
            r = Rect(x, y, min(w, s.width), min(h, s.height - y))
            level["rect"] = r
            box = s.sub(Rect(r.x, r.y, r.w, r.h))
            box.box(None, border="light", style=th.border_focus, fill=th.panel)
            body = box.sub(Rect(1, 1, max(0, r.w - 2), max(0, r.h - 2)))
            for i, row in enumerate(rows[:body.height]):
                if row.kind == "line":
                    body.text(0, i, "─" * body.width, th.border)
                    continue
                sel = i == level["sel"]
                base = th.highlight if sel else (th.text if row.enabled else th.muted)
                body.text(0, i, " " * body.width, base)
                cx = 1
                if has_mark:
                    body.text(cx, i, row.mark or " ", base if sel else (th.accent if row.enabled else th.muted))
                    cx += 2
                if has_icon:
                    body.text(cx, i, row.icon, base)
                    cx += lead - (2 if has_mark else 0)
                body.text(cx, i, row.label, base)
                if row.kind == "sub":
                    body.text(body.width - 2, i, "▸", base)
                elif row.key:
                    body.text(body.width - 1 - display_width(row.key), i, row.key,
                              base if sel else th.muted)


def open_context_menu(app: Any, items: Sequence[Any], x: int, y: int) -> MenuScene:
    """Open a menu of ``items`` at screen cell ``(x, y)`` (where the right-click was), kept on
    the screen. Returns its scene."""
    scene = MenuScene(items, x, y)
    app.push(scene)
    return scene


__all__ = ["MenuBar", "Dropdown", "Entry", "MenuScene", "open_context_menu"]
