"""Toolbars, tooltips and status bars, built on actions::

    from hearthglyph.term.toolbar import Section, StatusBar, Toolbar, Tooltip

    self.toolbar = Toolbar(["file.new", "file.save", "|", "edit.cut", "edit.copy", "|",
                            "view.zoom-1", "view.zoom-2"])
    self.status = StatusBar([Section(lambda: self.message),
                             Section(lambda: f"Ln {self.row}", width=10, tip="where the cursor is"),
                             Section(lambda: theme_name(), width=8, on_click=self.next_theme)])
    self.tips = Tooltip()

    def handle(self, ev):
        if self.toolbar.handle(ev, self.app) or self.status.handle(ev):
            return True

    def update(self, dt):
        self.tips.update(dt, self.toolbar.tip() or self.status.tip())

    def draw(self, s):
        self.toolbar.draw(s.sub(0, 1, s.width, 1))
        self.status.draw(s.sub(0, s.height - 1, s.width, 1))
        self.tips.draw(s)                                   # last, over everything

A toolbar button is an action's id (its icon, label, keys, tick and whether it's enabled all
come from the action), a :class:`Tool` for something that isn't an action, or ``"|"`` for a gap.
Toggles show pressed while they're on. Give the toolbar a key to focus it (``focus_keys``) and
←→ move along it, enter presses, esc leaves.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from ..errors import HearthTypeError, HearthValueError
from .buffer import Surface
from .keys import Key, Mouse
from .width import display_width, truncate


def _call(v: Any) -> Any:
    try:
        return v() if callable(v) else v
    except Exception:                                    # noqa: BLE001 - a broken check: off
        return False


@dataclass(eq=False)
class Tool:
    """A toolbar button that isn't a keymap action: an ``icon`` (or short text), what it
    ``run``\\s, its ``label`` and ``tip`` for the tooltip, and optionally ``checked`` and
    ``enabled`` (True/False or functions)."""
    icon: str
    run: Callable[[], Any]
    label: str = ""
    tip: str = ""
    checked: Any = None
    enabled: Any = True


@dataclass
class _Button:
    icon: str
    label: str
    tip: str
    pressed: bool
    enabled: bool
    run: Callable[[], Any] | None


class Toolbar:
    """A row of buttons.

    :param items: action ids, :class:`Tool`\\s, and ``"|"`` for gaps
    :param labels: show each button's label after its icon (``"↓ Save"``)
    :param focus_keys: keys that put the keyboard on the toolbar (none by default)
    """

    def __init__(self, items: Sequence[Any], labels: bool = False, focus_keys: Sequence[str] = ()):
        items = list(items)
        for it in items:
            if not (it == "|" or isinstance(it, (str, Tool))):
                raise HearthTypeError(f"a toolbar item is an action id, a Tool or '|', not {type(it).__name__}",
                                      value=it)
        if not items:
            raise HearthValueError("a toolbar needs at least one button")
        self.items = items
        self.labels = labels
        self.focus_keys = tuple(focus_keys)
        self.focused = False
        self.index = 0                              # the button the keyboard is on
        self.hover: int | None = None               # the button the mouse is over
        self.spans: list[tuple[int, int, int]] = [] # (start, end, item index) on the screen
        self.where = (0, 0)
        self.app: Any = None

    # -------------------------------------------------------------- what's on it
    def _button(self, it: Any) -> _Button | None:
        if it == "|":
            return None
        if isinstance(it, Tool):
            return _Button(it.icon, it.label, it.tip, bool(_call(it.checked)), bool(_call(it.enabled)), it.run)
        from .keymap import Keymap, key_label
        app = self.app
        a = None
        scenes = list(reversed(getattr(app, "stack", None) or [getattr(app, "scene", None)]))
        # the scenes from the top down (a menu open over the toolbar's scene has no actions of its own)
        for km in [getattr(sc, "keymap", None) for sc in scenes] + [getattr(app, "keymap", None)]:
            if isinstance(km, Keymap) and it in km:
                a = km[it]
                break
        if a is None:
            return _Button("?", it, "", False, False, None)
        tip = a.label + (f"  ({key_label(a.keys[0])})" if a.keys else "") + (f" — {a.hint}" if a.hint else "")
        return _Button(a.icon or a.label[:1], a.label, tip, bool(a.is_checked), a.enabled, a.trigger)

    def buttons(self) -> list[_Button | None]:
        """What each item shows now (None for gaps)."""
        return [self._button(it) for it in self.items]

    def _usable(self) -> list[int]:
        return [i for i, b in enumerate(self.buttons()) if b is not None]

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        """Draw the buttons on a one-row surface."""
        from .theme import current
        th = current()
        self.where = (s.rect.x, s.rect.y)
        s.text(0, 0, " " * s.width, th.panel)
        x = 1
        self.spans = []
        for i, b in enumerate(self.buttons()):
            if b is None:
                x = s.text(x, 0, " │ ", th.border)
                continue
            text = f" {b.icon} " + (f"{b.label} " if self.labels and b.label else "")
            if not b.enabled:
                style = th.muted
            elif b.pressed:
                style = th.highlight
            elif i == self.hover or (self.focused and i == self.index):
                style = th.highlight_dim + "bold"
            else:
                style = th.text
            start = x
            x = s.text(x, 0, text, style)
            if self.focused and i == self.index:
                s.text(start, 0, "›", th.accent)
            self.spans.append((start, x, i))
            if x >= s.width:
                break

    def at(self, x: int, y: int) -> int | None:
        """Which item is at screen cell ``(x, y)``, if any."""
        bx, by = self.where
        if y != by:
            return None
        for a, b, i in self.spans:
            if a <= x - bx < b:
                return i
        return None

    def where_is(self, index: int) -> tuple[int, int]:
        """The screen cell just under button ``index`` (for its tooltip)."""
        for a, _b, i in self.spans:
            if i == index:
                return self.where[0] + a, self.where[1] + 1
        return self.where[0], self.where[1] + 1

    # -------------------------------------------------------------- input
    def press(self, index: int) -> bool:
        """Press button ``index``: run it if it's enabled; returns whether it ran."""
        b = self._button(self.items[index])
        if b is None or not b.enabled or b.run is None:
            return False
        b.run()
        return True

    def handle(self, ev: Any, app: Any = None) -> bool:
        """Clicks on buttons, the mouse passing over them, and the keyboard when focused."""
        if app is not None:
            self.app = app
        if isinstance(ev, Mouse):
            i = self.at(ev.x, ev.y)
            if ev.action in ("move", "drag"):
                self.hover = i
                return False                           # others may want to know where it is
            if ev.action == "press" and ev.button == "left" and i is not None:
                self.focused = False
                self.press(i)
                return True
            return False
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if not self.focused:
            if k in self.focus_keys:
                usable = self._usable()
                if usable:
                    self.focused = True
                    self.index = self.index if self.index in usable else usable[0]
                return True
            return False
        usable = self._usable()
        if k in ("left", "right") and usable:
            pos = usable.index(self.index) if self.index in usable else 0
            self.index = usable[(pos + (1 if k == "right" else -1)) % len(usable)]
        elif k in ("enter", "space"):
            self.press(self.index)
        elif k in ("escape", "tab") or k in self.focus_keys:
            self.focused = False
        else:
            return False
        return True

    def tip(self) -> tuple[str, int, int, bool] | None:
        """The tooltip for the button the mouse is over (shown after a moment) or the keyboard
        is on (shown at once): ``(text, x, y, now)``, or None."""
        if self.focused and 0 <= self.index < len(self.items):
            b = self._button(self.items[self.index])
            if b is not None and b.tip:
                return (b.tip, *self.where_is(self.index), True)
        if self.hover is not None:
            b = self._button(self.items[self.hover])
            if b is not None and b.tip:
                return (b.tip, *self.where_is(self.hover), False)
        return None


class Tooltip:
    """A small box of help that shows when the mouse rests on something (after ``delay``
    seconds) or at once for what the keyboard is on, and goes when the pointer moves off.

    Each frame, tell it what's under the pointer with :meth:`update` (the ``tip`` of a toolbar
    or status bar, or your own ``(text, x, y, now)``), and :meth:`draw` it last.
    """

    def __init__(self, delay: float = 0.5):
        self.delay = delay
        self.text: str = ""
        self.at = (0, 0)
        self.waited = 0.0
        self.showing = False

    def update(self, dt: float, tip: "tuple[str, int, int, bool] | None") -> bool:
        """Move time on by ``dt`` with ``tip`` being what's pointed at now. Returns True when
        it has just appeared or gone (a scene that isn't animated should redraw then:
        ``self.app.dirty = True``)."""
        was = self.showing
        if tip is None:
            self.text, self.waited, self.showing = "", 0.0, False
            return was
        text, x, y, now = tip
        if text != self.text:
            self.text, self.at, self.waited = text, (x, y), 0.0
            self.showing = False
        self.waited += dt
        self.showing = now or self.waited >= self.delay
        return self.showing != was

    def hide(self) -> None:
        """Hide it until the pointer moves onto something else (after a click or a key)."""
        self.showing = False
        self.waited = -1e9

    def draw(self, s: Surface) -> None:
        """Draw it, if it's showing (call this after everything else)."""
        if not self.showing or not self.text:
            return
        from .theme import current
        th = current()
        text = truncate(self.text, max(4, s.width - 4))
        w = display_width(text) + 2
        x, y = self.at
        x = max(0, min(x, s.width - w))
        if y >= s.height:                                  # no room below: above it instead
            y = self.at[1] - 2
        y = max(0, y)
        s.text(x, y, f" {text} ", th.base + "reverse")     # the screen's colours turned round


@dataclass(eq=False)
class Section:
    """A part of a status bar: ``text`` (or a function giving it), ``width`` cells (None: a
    share of what's left), ``align`` ``"left"``, ``"right"`` or ``"center"``, a ``tip`` for the
    tooltip and an ``on_click``."""
    text: Any
    width: int | None = None
    align: str = "left"
    tip: str = ""
    on_click: Callable[[], Any] | None = None
    style: str = ""


class StatusBar:
    """A row of :class:`Section`\\s, split by thin lines, along the bottom of a scene."""

    def __init__(self, sections: Sequence[Section]):
        sections = list(sections)
        for sec in sections:
            if not isinstance(sec, Section):
                raise HearthTypeError(f"a status bar takes Sections, not {type(sec).__name__}", value=sec)
            if sec.align not in ("left", "right", "center"):
                raise HearthValueError(f"align is left, right or center, not {sec.align!r}", value=sec.align)
        if not sections:
            raise HearthValueError("a status bar needs at least one section")
        self.sections = sections
        self.spans: list[tuple[int, int]] = []
        self.where = (0, 0)
        self.hover: int | None = None

    def _widths(self, total: int) -> list[int]:
        fixed = sum(s.width or 0 for s in self.sections) + (len(self.sections) - 1)
        flex = [s for s in self.sections if s.width is None]
        room = max(0, total - fixed)
        share, extra = (divmod(room, len(flex)) if flex else (0, 0))
        out = []
        for s in self.sections:
            if s.width is not None:
                out.append(s.width)
            else:
                out.append(share + (1 if extra > 0 else 0))
                extra -= 1
        return out

    def draw(self, s: Surface) -> None:
        """Draw the sections on a one-row surface."""
        from .theme import current
        th = current()
        self.where = (s.rect.x, s.rect.y)
        s.text(0, 0, " " * s.width, th.highlight_dim)
        x = 0
        self.spans = []
        for n, (sec, w) in enumerate(zip(self.sections, self._widths(s.width))):
            if n:
                x = s.text(x, 0, "│", th.highlight_dim + "dim")
            text = str(_call(sec.text) or "")
            text = truncate(text, max(0, w - 2))
            room = max(0, w - 2)
            pad = {"left": 0, "right": room - display_width(text), "center": (room - display_width(text)) // 2}[sec.align]
            style = th.highlight_dim + (sec.style or "") + ("bold" if n == self.hover and sec.on_click else "")
            s.text(x, 0, " " * w, style)
            s.text(x + 1 + max(0, pad), 0, text, style)
            self.spans.append((x, x + w))
            x += w

    def at(self, x: int, y: int) -> int | None:
        """Which section is at screen cell ``(x, y)``, if any."""
        bx, by = self.where
        if y != by:
            return None
        for i, (a, b) in enumerate(self.spans):
            if a <= x - bx < b:
                return i
        return None

    def handle(self, ev: Any) -> bool:
        """Clicks on sections (running their ``on_click``) and the mouse passing over them."""
        if not isinstance(ev, Mouse):
            return False
        i = self.at(ev.x, ev.y)
        if ev.action in ("move", "drag"):
            self.hover = i
            return False
        if ev.action == "press" and ev.button == "left" and i is not None and self.sections[i].on_click:
            self.sections[i].on_click()
            return True
        return False

    def tip(self) -> tuple[str, int, int, bool] | None:
        """The tooltip for the section the mouse is over: ``(text, x, y, now)``, or None."""
        if self.hover is None or not self.sections[self.hover].tip:
            return None
        a, _b = self.spans[self.hover] if self.hover < len(self.spans) else (0, 0)
        return self.sections[self.hover].tip, self.where[0] + a, self.where[1] - 1, False


__all__ = ["Toolbar", "Tool", "Tooltip", "StatusBar", "Section"]
