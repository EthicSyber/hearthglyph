"""A menu bar, toolbar and right-click menu made from a scene's command list.

Editors that already list their commands for the palette (``commands()`` giving
:class:`~hearthglyph.term.dialogs.Command`\\s with a ``group``) get the desktop-style pieces of
UI 2.0 from that one list: a menu per group, toolbar buttons for chosen commands, and a
right-click menu. Everything is worked out afresh as it's drawn or opened, so labels like
"Undo paint" and greyed-out commands stay right::

    self.chrome = Chrome(self.commands, order=["File", "Edit", "View"],
                         tools=[("Save", "↓"), ("Undo", "↶"), ("Redo", "↷"), "|", ("Play it", "▶")],
                         context=self.right_click)

    def handle(self, ev):
        if self.chrome.handle(ev, self.app):     # menus, toolbar, right-click
            return True
        ...

    def update(self, dt):
        if self.chrome.update(dt):               # a tooltip came or went
            self.app.dirty = True

    def draw(self, s):
        s = self.chrome.draw(s)                  # the bars on top; draw the rest below
        ...
        self.chrome.draw_tips()                  # last

Give the scene ``mouse_moves = True`` so the terminal reports the mouse passing over the
toolbar (by default it only reports drags), or the tooltips only come for the keyboard.

``tools`` holds ``(label, icon)`` pairs, matched to commands whose label is or starts with
``label``, and ``"|"`` for a gap. ``context(x, y)`` gives the items for a right-click there
(:class:`~hearthglyph.term.menubar.Entry`\\s, made with :meth:`Chrome.entries`), or None to let
the click through.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Sequence

from .buffer import Surface
from .keys import Key, Mouse
from .menubar import Dropdown, Entry, MenuBar, open_context_menu
from .toolbar import Tool, Toolbar, Tooltip


def _key(k: str) -> str:
    if not k:
        return ""
    from .keymap import key_label
    try:
        return key_label(k)
    except Exception:                                    # noqa: BLE001 - a hint like "1-9": as it is
        return k


def entry(c: Any) -> Entry:
    """A menu :class:`~hearthglyph.term.menubar.Entry` for a palette ``Command``."""
    return Entry(c.label, c.action, _key(c.key), getattr(c, "icon", ""), getattr(c, "checked", None),
                 getattr(c, "radio", False), getattr(c, "enabled", True))


def _letters(titles: list[str]) -> list[str]:
    """Titles with ``&`` before a letter no earlier title has taken."""
    used: set[str] = set()
    out = []
    for t in titles:
        for i, ch in enumerate(t):
            if ch.isalpha() and ch.lower() not in used:
                used.add(ch.lower())
                out.append(t[:i] + "&" + t[i:])
                break
        else:
            out.append(t)
    return out


class Chrome:
    """A menu bar (and a toolbar, if ``tools`` are given) and right-click menus for a scene,
    from its ``commands`` (a list, or a function giving one). ``order`` lists the groups to
    show first, in order; the rest follow as they first appear, and commands with no group go
    in ``other``. ``hide`` names groups left off the bar (they're still in the palette)."""

    def __init__(self, commands: "Callable[[], Iterable[Any]] | Iterable[Any]", order: Sequence[str] = (),
                 tools: Sequence[Any] = (), context: Callable[[int, int], Any] | None = None,
                 other: str = "More", hide: Sequence[str] = (), keys: Sequence[str] = ("f10",)):
        self.commands = commands
        self.order = list(order)
        self.tools = list(tools)
        self.context = context
        self.other = other
        self.hide = set(hide)
        self.menubar = MenuBar([Dropdown("&File", ["-"])], keys)
        self.toolbar = Toolbar(["|"]) if self.tools else None
        self.tips = Tooltip()
        self._screen: Surface | None = None             # filled in when first drawn or opened

    # ---------------------------------------------------------------- parts
    def list(self) -> list:
        """The commands, now."""
        return list(self.commands() if callable(self.commands) else self.commands)

    def groups(self) -> dict[str, list]:
        """The commands by menu, in menu order."""
        found: dict[str, list] = {}
        for c in self.list():
            g = getattr(c, "group", "") or self.other
            if g in self.hide:
                continue
            found.setdefault(g, []).append(c)
        names = [g for g in self.order if g in found] + [g for g in found if g not in self.order]
        return {g: found[g] for g in names}

    def entries(self, *groups: str, where: Callable[[Any], bool] | None = None) -> list[Entry]:
        """Menu entries for the commands in ``groups`` (all of them when none are named),
        optionally only those ``where`` says yes to; for right-click menus."""
        return [entry(c) for c in self.list()
                if (not groups or (getattr(c, "group", "") or self.other) in groups) and (where is None or where(c))]

    def find(self, label: str) -> Any:
        """The command whose label is ``label`` or starts with it (None if there's none)."""
        cs = self.list()
        for c in cs:
            if c.label == label:
                return c
        for c in cs:
            if c.label.startswith(label):
                return c
        return None

    def refresh(self) -> None:
        """Rebuild the menus and toolbar from the commands (drawing and opening do this)."""
        groups = self.groups()
        titles = _letters(list(groups))
        if titles:
            self.menubar.menus = [Dropdown(t, [entry(c) for c in cs]) for t, cs in zip(titles, groups.values())]
        if self.toolbar is not None:
            items: list[Any] = []
            for t in self.tools:
                if t == "|":
                    if items and items[-1] != "|":
                        items.append("|")
                    continue
                label, icon = t
                c = self.find(label)
                if c is not None:
                    tip = c.label + (f"  ({_key(c.key)})" if c.key else "") + (f" — {c.hint}" if c.hint else "")
                    items.append(Tool(icon, c.action, c.label, tip, getattr(c, "checked", None),
                                      getattr(c, "enabled", True)))
            while items and items[-1] == "|":
                items.pop()
            self.toolbar.items = items or ["|"]

    @property
    def rows(self) -> int:
        """Rows the bars take at the top (1, or 2 with a toolbar)."""
        return 2 if self.toolbar is not None else 1

    # ---------------------------------------------------------------- input
    def handle(self, ev: Any, app: Any) -> bool:
        """Menus, toolbar and right-clicks; True when the event was theirs."""
        if isinstance(ev, Key) or (isinstance(ev, Mouse) and ev.action == "press"):
            self.tips.hide()
        if isinstance(ev, Key) and str(ev) in self.menubar.keys or isinstance(ev, Mouse) and ev.action == "press":
            self.refresh()
        if self.menubar.handle(ev, app):
            return True
        if self.toolbar is not None:
            self.toolbar.app = app
            if self.toolbar.handle(ev, app):
                return True
        if (self.context is not None and isinstance(ev, Mouse) and ev.button == "right"
                and ev.action == "press"):
            items = self.context(ev.x, ev.y)
            if items:
                open_context_menu(app, list(items), ev.x, ev.y)
                return True
        return False

    def update(self, dt: float) -> bool:
        """Move the tooltip's clock; True when it came or went (redraw)."""
        tip = self.toolbar.tip() if self.toolbar is not None else None
        return self.tips.update(dt, tip)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> Surface:
        """Draw the bars at the top of ``s`` and give back the surface below them."""
        self.refresh()
        self._screen = s
        self.menubar.draw(s.sub(0, 0, s.width, 1))
        if self.toolbar is not None:
            self.toolbar.draw(s.sub(0, 1, s.width, 1))
        return s.sub(0, self.rows, s.width, max(1, s.height - self.rows))

    def draw_tips(self, s: Surface | None = None) -> None:
        """Draw the toolbar's tooltip, over everything (call last)."""
        s = s or self._screen
        if s is not None:
            self.tips.draw(s)


__all__ = ["Chrome", "entry"]
