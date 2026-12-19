"""Containers: FocusGroup, Tabs, SplitPane, ScrollView, Form."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ...errors import (ErrorCollector, HearthErrorGroup, HearthIndexError, HearthTypeError, HearthValueError,
                       ValidationError)
from ..buffer import Surface
from ..color import Style
from ..keys import Key, Mouse
from ..layout import Rect
from ..width import display_width, truncate
from .basic import T, TextInput, Widget, scrollbar
from .controls import Button, Checkbox, RadioGroup, Select, Slider


class FocusGroup:
    """Keyboard focus across widgets: tab / shift+tab cycle, a click focuses.

    ``handle(ev)`` routes keys to the focused widget and mouse events to whichever
    widget was clicked, so a screen of controls needs only one line of plumbing."""

    def __init__(self, *widgets: Widget, wrap: bool = True):
        self.widgets: list[Widget] = []
        self.index = 0
        self.wrap = wrap
        for w in widgets:
            self.add(w)

    def add(self, w: Widget) -> Widget:
        """Add a widget to the group."""
        if not isinstance(w, Widget):
            raise HearthTypeError(f"FocusGroup holds widgets, got {type(w).__name__}")
        w._group = self  # type: ignore[attr-defined]
        self.widgets.append(w)
        self._sync()
        return w

    @property
    def focusable(self) -> list[Widget]:
        """Widgets that can take focus right now."""
        return [w for w in self.widgets if w.can_focus and not w.disabled]

    @property
    def current(self) -> Widget | None:
        """The focused widget (or None)."""
        f = self.focusable
        return f[self.index % len(f)] if f else None

    def focus(self, w: Widget) -> None:
        """Give focus to ``w``."""
        f = self.focusable
        if w not in f:
            raise HearthValueError("that widget can't take focus here (not in the group, disabled or unfocusable)")
        self.index = f.index(w)
        self._sync()

    def next(self, step: int = 1) -> None:
        """Move focus forward (or back with a negative step)."""
        f = self.focusable
        if not f:
            return
        i = self.index + step
        self.index = i % len(f) if self.wrap else max(0, min(len(f) - 1, i))
        self._sync()

    def _sync(self) -> None:
        cur = self.current
        for w in self.widgets:
            w.focused = w is cur

    def handle(self, ev) -> bool:
        """Tab cycles focus, clicks focus and reach the clicked widget, keys go to the focused one."""
        cur = self.current
        # an open dropdown owns all input
        for w in self.widgets:
            if isinstance(w, Select) and w.open:
                return w.handle(ev)
        if isinstance(ev, Key) and ev in ("tab", "shift+tab"):
            self.next(-1 if ev == "shift+tab" else 1)
            return True
        if isinstance(ev, Mouse):
            for w in self.widgets:
                if w.contains(ev.x, ev.y) and w.can_focus and not w.disabled and ev.action == "press":
                    self.focus(w)
                    break
            for w in self.widgets:
                if w.contains(ev.x, ev.y) and w.handle(ev):
                    return True
            return False
        if cur is not None and cur.handle(ev):
            return True
        # widgets with global shortcuts (e.g. ctrl+pagedown on Tabs) get a chance too;
        # every widget ignores plain keys unless it is focused, so this is safe
        for w in self.widgets:
            if w is not cur and not w.disabled and w.handle(ev):
                return True
        return False

    def draw_overlays(self, screen: Surface) -> None:
        """Draw open dropdowns on top of everything (call after drawing)."""
        for w in self.widgets:                           # open lists: dropdowns, a combo box's suggestions
            if hasattr(w, "draw_overlay"):
                w.draw_overlay(screen)


class Tabs(Widget):
    """A tab bar. ``draw()`` returns the content surface below the bar.

    Keys (when focused): ←→; anywhere: ``ctrl+pagedown``/``ctrl+pageup`` or alt+1..9."""
    can_focus = True

    def __init__(self, titles: Sequence[str], on_change: Callable[[int], Any] | None = None, index: int = 0):
        super().__init__()
        self.titles = list(titles)
        if not self.titles:
            raise HearthValueError("Tabs needs at least one title")
        if not 0 <= index < len(self.titles):
            raise HearthIndexError(f"tab {index} out of range")
        self.index = index
        self.on_change = on_change
        self._spots: list[Rect] = []

    def layout_state(self) -> dict[str, Any]:
        """What :class:`~hearthglyph.term.layouts.Layouts` remembers: the chosen tab (by title)."""
        return {"tab": self.titles[self.index]}

    def restore_layout(self, state: dict[str, Any]) -> None:
        """Put back what :meth:`layout_state` gave (a tab that no longer exists is ignored)."""
        if state.get("tab") in self.titles:
            self.index = self.titles.index(state["tab"])

    @property
    def title(self) -> str:
        """Title of the selected tab."""
        return self.titles[self.index]

    def select(self, i: int) -> None:
        """Select tab ``i`` and call ``on_change``."""
        if not 0 <= i < len(self.titles):
            raise HearthIndexError(f"tab {i} out of range (0-{len(self.titles) - 1})")
        if i != self.index:
            self.index = i
            if self.on_change:
                self.on_change(i)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action == "press":
            for i, r in enumerate(self._spots):
                if r.contains(ev.x, ev.y):
                    self.select(i)
                    return True
            return False
        if not isinstance(ev, Key):
            return False
        if ev == "ctrl+pagedown" or (self.focused and ev in ("right", "l")):
            self.select((self.index + 1) % len(self.titles))
        elif ev == "ctrl+pageup" or (self.focused and ev in ("left", "h")):
            self.select((self.index - 1) % len(self.titles))
        elif ev.alt and ev.name.isdigit() and 1 <= int(ev.name) <= len(self.titles):
            self.select(int(ev.name) - 1)
        else:
            return False
        return True

    def draw(self, s: Surface) -> Surface:
        super().draw(s)
        th = T()
        self._spots = []
        x = 0
        s.hline(0, 1, s.width, "─", th.border)
        for i, t in enumerate(self.titles):
            label = f" {t} "
            w = display_width(label)
            if x + w > s.width:
                s.text(max(0, s.width - 1), 0, "…", th.muted)
                break
            active = i == self.index
            st = (th.highlight if self.focused else th.title + Style(bg=th.panel.bg)) if active else th.muted
            s.text(x, 0, label, st)
            if active:
                s.text(x, 1, "▀" * w, Style(fg=(th.border_focus.fg if self.focused else th.title.fg)))
            ax, ay = s.to_abs(x, 0)
            self._spots.append(Rect(ax, ay, w, 1))
            x += w + 1
        return s.sub(0, 2, s.width, max(0, s.height - 2))


class SplitPane(Widget):
    """Two panes with a draggable divider. ``draw(s)`` returns ``(first, second)``.

    Drag the divider with the mouse, or use alt+arrows when focused."""
    can_focus = True

    def __init__(self, vertical: bool = True, ratio: float = 0.5, min_first: int = 4, min_second: int = 4):
        super().__init__()
        if not 0.0 < ratio < 1.0:
            raise HearthValueError(f"ratio must be between 0 and 1, got {ratio}")
        if min_first < 0 or min_second < 0:
            raise HearthValueError("minimum pane sizes can't be negative")
        self.vertical = vertical   # True: side by side with a vertical divider
        self.ratio = ratio
        self.min_first, self.min_second = min_first, min_second
        self._divider: Rect | None = None
        self._dragging = False

    def layout_state(self) -> dict[str, Any]:
        """What :class:`~hearthglyph.term.layouts.Layouts` remembers: where the divider is."""
        return {"ratio": round(self.ratio, 4)}

    def restore_layout(self, state: dict[str, Any]) -> None:
        """Put back what :meth:`layout_state` gave (bad values are ignored)."""
        r = state.get("ratio")
        if isinstance(r, (int, float)) and not isinstance(r, bool) and 0.05 <= r <= 0.95:
            self.ratio = float(r)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and self._surface is not None:
            r = self._surface.rect
            if ev.action == "press" and self._divider and self._divider.contains(ev.x, ev.y):
                self._dragging = True
                return True
            if ev.action == "release":
                was, self._dragging = self._dragging, False
                return was
            if ev.action == "drag" and self._dragging:
                total = r.w if self.vertical else r.h
                pos = (ev.x - r.x) if self.vertical else (ev.y - r.y)
                self.ratio = max(0.05, min(0.95, pos / max(1, total)))
                return True
            return False
        if self.focused and isinstance(ev, Key):
            step = {"alt+left": -0.05, "alt+up": -0.05, "alt+right": 0.05, "alt+down": 0.05}.get(str(ev))
            if step is not None:
                self.ratio = max(0.05, min(0.95, self.ratio + step))
                return True
        return False

    def draw(self, s: Surface) -> tuple[Surface, Surface]:
        super().draw(s)
        th = T()
        total = s.width if self.vertical else s.height
        first = int(round((total - 1) * self.ratio))
        first = max(min(self.min_first, total - 1), min(first, total - 1 - self.min_second))
        first = max(0, min(first, total - 1))
        st = th.border_focus if (self.focused or self._dragging) else th.border
        if self.vertical:
            s.vline(first, 0, s.height, "┃" if self._dragging else "│", st)
            ax, ay = s.to_abs(first, 0)
            self._divider = Rect(ax, ay, 1, s.height)
            return s.sub(0, 0, first, s.height), s.sub(first + 1, 0, s.width - first - 1, s.height)
        s.hline(0, first, s.width, "━" if self._dragging else "─", st)
        ax, ay = s.to_abs(0, first)
        self._divider = Rect(ax, ay, s.width, 1)
        return s.sub(0, 0, s.width, first), s.sub(0, first + 1, s.width, s.height - first - 1)


class ScrollView(Widget):
    """Scrolls arbitrary content taller than the view.

    ``draw(s, height, paint)`` calls ``paint(surface)`` with a surface that is
    ``height`` rows tall in content coordinates; only the visible part is shown."""
    can_focus = True

    def __init__(self):
        super().__init__()
        self.offset = 0
        self.content_height = 0
        self._view_h = 1

    def scroll_to(self, row: int) -> None:
        """Make a content row visible."""
        if row < self.offset:
            self.offset = row
        elif row >= self.offset + self._view_h:
            self.offset = row - self._view_h + 1
        self._clamp()

    def _clamp(self) -> None:
        self.offset = max(0, min(self.offset, max(0, self.content_height - self._view_h)))

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and self.contains(ev.x, ev.y) and ev.action in ("scroll_up", "scroll_down"):
            self.offset += 3 if ev.action == "scroll_down" else -3
            self._clamp()
            return True
        if self.focused and isinstance(ev, Key):
            moves = {"up": -1, "k": -1, "down": 1, "j": 1, "pageup": -(self._view_h - 1),
                     "pagedown": self._view_h - 1, "home": -10 ** 9, "end": 10 ** 9}
            if str(ev) in moves:
                self.offset += moves[str(ev)]
                self._clamp()
                return True
        return False

    def draw(self, s: Surface, height: int = 0, paint: Callable[[Surface], Any] | None = None) -> None:
        super().draw(s)
        if height < 0:
            raise HearthValueError("content height can't be negative")
        self.content_height = height
        self._view_h = s.height
        self._clamp()
        view = s.sub(0, 0, s.width - 1, s.height)
        if paint is not None:
            paint(view.sub(0, -self.offset, view.width, height))
        scrollbar(s, s.width - 1, 0, s.height, self.offset, s.height, height)


# ===================================================================== forms
Validator = Callable[[Any], Any]


def required(value: Any) -> None:
    if value in (None, "", [], ()):
        raise ValidationError("this field is required")


def length(lo: int = 0, hi: int | None = None) -> Validator:
    def check(value: Any) -> None:
        n = len(value or "")
        if n < lo:
            raise ValidationError(f"needs at least {lo} characters")
        if hi is not None and n > hi:
            raise ValidationError(f"at most {hi} characters")
    return check


def number(lo: float | None = None, hi: float | None = None, integer: bool = False) -> Validator:
    def check(value: Any) -> None:
        try:
            v = int(value) if integer else float(value)
        except (TypeError, ValueError) as e:
            raise ValidationError(f"must be {'a whole number' if integer else 'a number'}", cause=e) from e
        if lo is not None and v < lo:
            raise ValidationError(f"must be at least {lo}")
        if hi is not None and v > hi:
            raise ValidationError(f"must be at most {hi}")
    return check


def matches(pattern: str, message: str = "has the wrong format") -> Validator:
    import re
    rx = re.compile(pattern)

    def check(value: Any) -> None:
        if not rx.fullmatch(str(value or "")):
            raise ValidationError(message)
    return check


@dataclass
class Field:
    """A labelled form field wrapping any value widget (TextInput, Checkbox, Select...)."""
    name: str
    label: str
    widget: Widget
    validators: list[Validator] = field(default_factory=list)
    help: str = ""
    error: str | None = None

    @property
    def value(self) -> Any:
        """Current value of the field's widget."""
        w = self.widget
        return w.value if hasattr(w, "value") else None

    def validate(self) -> None:
        """Run the validators; raises ValidationError with ``field`` set."""
        self.error = None
        try:
            for check in self.validators:
                check(self.value)
            if isinstance(self.widget, TextInput):
                self.widget.validate()
        except ValidationError as e:
            self.error = e.message
            raise ValidationError(e.message, field=self.name, value=self.value, cause=e.cause) from e


class Form(Widget):
    """Labelled fields, a submit button, and validation that reports *every* problem.

    ``submit()`` validates all fields; failures are collected into one
    :class:`~hearthglyph.errors.HearthErrorGroup` (each a ``ValidationError`` with
    ``field`` set), shown inline under the fields and raised to the caller only
    if ``raise_errors`` is True. On success ``on_submit(values)`` is called."""
    can_focus = False

    def __init__(self, fields: Sequence[Field], on_submit: Callable[[dict[str, Any]], Any] | None = None,
                 submit_label: str = "Submit", label_width: int | None = None):
        super().__init__()
        names = [f.name for f in fields]
        if len(set(names)) != len(names):
            raise HearthValueError("form field names must be unique", value=names)
        self.fields = list(fields)
        self.on_submit = on_submit
        self.button = Button(submit_label, self.submit, kind="primary")
        self.group = FocusGroup(*[f.widget for f in self.fields], self.button)
        self.label_width = label_width or max((display_width(f.label) for f in self.fields), default=0) + 2
        self.errors: HearthErrorGroup | None = None
        self.raise_errors = False
        self.scroll = ScrollView()

    @property
    def values(self) -> dict[str, Any]:
        """``{field name: value}`` for every field."""
        return {f.name: f.value for f in self.fields}

    def __getitem__(self, name: str) -> Field:
        for f in self.fields:
            if f.name == name:
                return f
        from ...errors import HearthKeyError
        raise HearthKeyError(f"no field {name!r}", key=name)

    def validate(self) -> None:
        """Raise a HearthErrorGroup listing every invalid field."""
        collector = ErrorCollector("the form has errors")
        for f in self.fields:
            with collector.check(f.name):
                f.validate()
        self.errors = collector.group if collector.group else None
        collector.group.raise_if_any()

    def submit(self) -> bool:
        """Validate; on success call ``on_submit(values)`` and return True."""
        try:
            self.validate()
        except HearthErrorGroup:
            first = next(f for f in self.fields if f.error)
            self.group.focus(first.widget) if first.widget.can_focus else None
            if self.raise_errors:
                raise
            return False
        if self.on_submit:
            self.on_submit(self.values)
        return True

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "ctrl+s":
            self.submit()
            return True
        if isinstance(ev, Key) and ev == "enter" and isinstance(self.group.current, TextInput):
            self.group.next()
            return True
        return self.group.handle(ev) or self.scroll.handle(ev)

    def _row_height(self, f: Field) -> int:
        h = 1
        if isinstance(f.widget, RadioGroup) and not f.widget.horizontal:
            h = len(f.widget.options)
        return h + (1 if (f.error or f.help) else 0) + 1

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        heights = [self._row_height(f) for f in self.fields]
        total = sum(heights) + 2

        def paint(c: Surface) -> None:
            y = 0
            lw = self.label_width
            for f, h in zip(self.fields, heights):
                focused = f.widget.focused
                c.text(0, y, truncate(f.label, lw - 1), th.accent if focused else th.text)
                wh = h - 1 - (1 if (f.error or f.help) else 0)
                ww = c.width - lw
                if isinstance(f.widget, (Checkbox, Button)):
                    ww = min(ww, display_width(getattr(f.widget, "label", "")) + 8)
                if isinstance(f.widget, TextInput):
                    c.fill(" ", Style.parse("on #241e1a"), Rect(lw, y, ww, 1))
                f.widget.draw(c.sub(lw, y, ww, wh))
                if f.error:
                    c.text(lw, y + wh, f"✖ {f.error}", th.bad)
                elif f.help:
                    c.text(lw, y + wh, f.help, th.muted)
                y += h
            self.button.draw(c.sub(self.label_width, y, self.button.width, 1))
            if self.errors:
                c.text(self.label_width + self.button.width + 2, y,
                       f"{len(self.errors)} problem{'s' if len(self.errors) != 1 else ''} to fix", th.bad)
        self.scroll.draw(s, total, paint)

    def draw_overlays(self, screen: Surface) -> None:
        """Draw open dropdowns on top (call after drawing the screen)."""
        self.group.draw_overlays(screen)


__all__ = ["FocusGroup", "Tabs", "SplitPane", "ScrollView", "Field", "Form", "required", "length", "number",
           "matches", "Slider"]
