"""Form controls: Button, Checkbox, Switch, RadioGroup, Select, Slider.

All controls are focusable (``can_focus = True``) and follow the same rules:
``enter``/``space`` activates, arrows adjust, mouse clicks work, and a disabled
control ignores input and draws dimmed.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Sequence

from ...errors import HearthIndexError, HearthTypeError, HearthValueError
from ..buffer import Surface
from ..color import Style
from ..keys import Key, Mouse
from ..layout import Rect
from ..width import display_width, truncate
from .basic import T, Widget, scrollbar


def _clicked(w: Widget, ev) -> bool:
    return isinstance(ev, Mouse) and ev.action == "press" and ev.button == "left" and w.contains(ev.x, ev.y)


class Button(Widget):
    """``[ Label ]`` - ``on_press()`` on enter/space/click. ``kind``: default, primary, danger."""
    can_focus = True

    def __init__(self, label: str, on_press: Callable[[], Any] | None = None, kind: str = "default"):
        super().__init__()
        if kind not in ("default", "primary", "danger"):
            raise HearthValueError(f"unknown button kind {kind!r}", hint="default, primary or danger")
        self.label = label
        self.on_press = on_press
        self.kind = kind

    @property
    def width(self) -> int:
        """Width the button needs, in cells."""
        return display_width(self.label) + 4

    def press(self) -> None:
        """Call ``on_press`` (unless disabled)."""
        if not self.disabled and self.on_press:
            self.on_press()

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if _clicked(self, ev) or (self.focused and isinstance(ev, Key) and ev in ("enter", "space")):
            self.press()
            return True
        return False

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        if self.disabled:
            st = th.muted
        elif self.focused:
            st = th.highlight
        else:
            st = {"primary": Style.parse("bold #15110f on #c9733f"), "danger": Style.parse("bold #ffffff on #8a2a20")
                  }.get(self.kind, th.highlight_dim)
        s.text(0, 0, f" {truncate(self.label, max(1, s.width - 4))} ".center(min(s.width, self.width) - 2), st)
        s.text(0, 0, "▐", Style(fg=st.bg) if st.bg else st)
        s.text(min(s.width, self.width) - 1, 0, "▌", Style(fg=st.bg) if st.bg else st)


class Checkbox(Widget):
    """A labelled on/off box: ``[■] label``."""
    can_focus = True

    def __init__(self, label: str, checked: bool = False, on_change: Callable[[bool], Any] | None = None):
        super().__init__()
        self.label = label
        self.checked = bool(checked)
        self.on_change = on_change

    @property
    def value(self) -> bool:
        """True when checked."""
        return self.checked

    def toggle(self) -> None:
        """Flip the value and call ``on_change``."""
        if self.disabled:
            return
        self.checked = not self.checked
        if self.on_change:
            self.on_change(self.checked)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if _clicked(self, ev) or (self.focused and isinstance(ev, Key) and ev in ("enter", "space")):
            self.toggle()
            return True
        return False

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        box = "[■]" if self.checked else "[ ]"
        st = th.muted if self.disabled else (th.accent if self.focused else th.text)
        x = s.text(0, 0, box, th.good if self.checked and not self.disabled else st)
        s.text(x + 1, 0, self.label, st + (Style.parse("underline") if self.focused else Style()))


class Switch(Checkbox):
    """An on/off switch (same API as Checkbox)."""

    def draw(self, s: Surface) -> None:
        Widget.draw(self, s)
        th = T()
        on = self.checked
        track = Style.parse("#15110f on #7ccf6b" if on else "#e8e0d4 on #4a3f38")
        if self.disabled:
            track = th.muted
        s.text(0, 0, " ON ●" if on else "● OFF", track + (Style.parse("bold") if self.focused else Style()))
        s.text(6, 0, self.label, th.accent if self.focused else (th.muted if self.disabled else th.text))


class RadioGroup(Widget):
    """One choice from several. ``options`` are strings or ``(label, value)`` pairs."""
    can_focus = True

    def __init__(self, options: Iterable["str | tuple[str, Any]"], value: Any = None,
                 on_change: Callable[[Any], Any] | None = None, horizontal: bool = False):
        super().__init__()
        self.options = [(o, o) if isinstance(o, str) else (str(o[0]), o[1]) for o in options]
        if not self.options:
            raise HearthValueError("RadioGroup needs at least one option")
        values = [v for _, v in self.options]
        if value is not None and value not in values:
            raise HearthValueError(f"{value!r} is not one of the options", value=value)
        self.index = values.index(value) if value is not None else 0
        self.cursor = self.index
        self.on_change = on_change
        self.horizontal = horizontal
        self._spots: list[Rect] = []

    @property
    def value(self) -> Any:
        """Value of the selected option."""
        return self.options[self.index][1]

    def select(self, i: int) -> None:
        """Select option ``i``."""
        if not 0 <= i < len(self.options):
            raise HearthIndexError(f"option {i} out of range (0-{len(self.options) - 1})")
        changed = i != self.index
        self.index = self.cursor = i
        if changed and self.on_change:
            self.on_change(self.value)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and ev.action == "press":
            for i, r in enumerate(self._spots):
                if r.contains(ev.x, ev.y):
                    self.select(i)
                    return True
            return False
        if not (self.focused and isinstance(ev, Key)):
            return False
        back, fwd = (("left", "h"), ("right", "l")) if self.horizontal else (("up", "k"), ("down", "j"))
        if ev in back:
            self.cursor = (self.cursor - 1) % len(self.options)
        elif ev in fwd:
            self.cursor = (self.cursor + 1) % len(self.options)
        elif ev in ("space", "enter"):
            self.select(self.cursor)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        self._spots = []
        x = y = 0
        for i, (label, _) in enumerate(self.options):
            mark = "(●)" if i == self.index else "( )"
            st = th.muted if self.disabled else (th.highlight if self.focused and i == self.cursor else th.text)
            text = f"{mark} {label}"
            s.text(x, y, text, st)
            ax, ay = s.to_abs(x, y)
            self._spots.append(Rect(ax, ay, display_width(text), 1))
            if self.horizontal:
                x += display_width(text) + 3
            else:
                y += 1


class Select(Widget):
    """A dropdown. Closed it shows the value; enter/click opens a list drawn over
    the area below (call :meth:`draw_overlay` after everything else, as ``Form`` does)."""
    can_focus = True

    def __init__(self, options: Sequence["str | tuple[str, Any]"], value: Any = None,
                 on_change: Callable[[Any], Any] | None = None, max_visible: int = 8):
        super().__init__()
        self.options = [(o, o) if isinstance(o, str) else (str(o[0]), o[1]) for o in options]
        if not self.options:
            raise HearthValueError("Select needs at least one option")
        values = [v for _, v in self.options]
        if value is not None and value not in values:
            raise HearthValueError(f"{value!r} is not one of the options", value=value)
        self.index = values.index(value) if value is not None else 0
        self.cursor = self.index
        self.open = False
        self.on_change = on_change
        self.max_visible = max(1, max_visible)
        self._overlay: Rect | None = None
        self._offset = 0

    @property
    def value(self) -> Any:
        """Value of the selected option."""
        return self.options[self.index][1]

    @property
    def label(self) -> str:
        """Label of the selected option."""
        return self.options[self.index][0]

    def choose(self, i: int) -> None:
        """Select option ``i`` and close the list."""
        changed = i != self.index
        self.index = self.cursor = i
        self.open = False
        if changed and self.on_change:
            self.on_change(self.value)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and ev.action in ("press", "scroll_up", "scroll_down"):
            if self.open and self._overlay and self._overlay.contains(ev.x, ev.y):
                if ev.action == "press":
                    self.choose(self._offset + ev.y - self._overlay.y)
                else:
                    self.cursor = max(0, min(len(self.options) - 1, self.cursor + (1 if ev.action == "scroll_down" else -1)))
                return True
            if self.contains(ev.x, ev.y) and ev.action == "press":
                self.open = not self.open
                return True
            if self.open and ev.action == "press":
                self.open = False
                return True
            return False
        if not (self.focused and isinstance(ev, Key)):
            return False
        if not self.open:
            if ev in ("enter", "space", "down"):
                self.open = True
                self.cursor = self.index
                return True
            return False
        if ev in ("up", "k"):
            self.cursor = max(0, self.cursor - 1)
        elif ev in ("down", "j"):
            self.cursor = min(len(self.options) - 1, self.cursor + 1)
        elif ev in ("enter", "space"):
            self.choose(self.cursor)
        elif ev == "escape":
            self.open = False
        else:
            return True  # an open dropdown swallows other keys
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        st = th.muted if self.disabled else (th.highlight if self.focused else th.highlight_dim)
        w = s.width
        s.fill(" ", st, Rect(0, 0, w, 1))
        s.text(1, 0, truncate(self.label, max(1, w - 4)), st)
        s.text(w - 2, 0, "▴" if self.open else "▾", st)

    def draw_overlay(self, screen: Surface) -> None:
        """Draw the open list. ``screen`` should be the full-screen surface."""
        if not self.open or self._surface is None:
            self._overlay = None
            return
        th = T()
        r = self._surface.rect
        h = min(len(self.options), self.max_visible)
        y = r.y + 1 if r.y + 1 + h <= screen.height else max(0, r.y - h)
        self._overlay = Rect(r.x, y, r.w, h)
        if self.cursor < self._offset:
            self._offset = self.cursor
        elif self.cursor >= self._offset + h:
            self._offset = self.cursor - h + 1
        s = screen.sub(self._overlay)
        s.fill(" ", th.panel)
        for i in range(h):
            n = self._offset + i
            label = self.options[n][0]
            st = th.highlight if n == self.cursor else (th.accent if n == self.index else th.text)
            s.fill(" ", st, Rect(0, i, s.width, 1))
            s.text(1, i, truncate(label, max(1, s.width - 2)), st)
        scrollbar(s, s.width - 1, 0, h, self._offset, h, len(self.options))


class Slider(Widget):
    """A numeric slider: left/right (shift for ×10), home/end, mouse click or drag."""
    can_focus = True

    def __init__(self, minimum: float = 0, maximum: float = 100, value: float | None = None, step: float = 1,
                 on_change: Callable[[float], Any] | None = None, fmt: str = "{:g}"):
        super().__init__()
        if not isinstance(minimum, (int, float)) or not isinstance(maximum, (int, float)):
            raise HearthTypeError("slider bounds must be numbers")
        if maximum <= minimum:
            raise HearthValueError(f"maximum ({maximum}) must be greater than minimum ({minimum})")
        if step <= 0:
            raise HearthValueError(f"step must be positive, got {step}")
        self.min, self.max, self.step = minimum, maximum, step
        self.value = minimum if value is None else value
        self._clamp()
        self.on_change = on_change
        self.fmt = fmt
        self._track: Rect | None = None

    def _clamp(self) -> None:
        steps = round((self.value - self.min) / self.step)
        self.value = max(self.min, min(self.max, self.min + steps * self.step))
        if isinstance(self.step, int) and isinstance(self.min, int):
            self.value = int(self.value)

    def set(self, value: float) -> None:
        """Set the value (snapped to the step and clamped) and call ``on_change``."""
        before = self.value
        self.value = value
        self._clamp()
        if self.value != before and self.on_change:
            self.on_change(self.value)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and ev.action in ("press", "drag") and self._track and \
                self._track.contains(ev.x, ev.y if ev.action == "press" else self._track.y):
            frac = (ev.x - self._track.x) / max(1, self._track.w - 1)
            self.set(self.min + frac * (self.max - self.min))
            return True
        if not (self.focused and isinstance(ev, Key)):
            return False
        big = 10 * self.step
        moves = {"left": -self.step, "h": -self.step, "right": self.step, "l": self.step,
                 "shift+left": -big, "shift+right": big, "pagedown": -big, "pageup": big}
        if str(ev) in moves:
            self.set(self.value + moves[str(ev)])
        elif ev == "home":
            self.set(self.min)
        elif ev == "end":
            self.set(self.max)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        label = self.fmt.format(self.value)
        w = max(3, s.width - len(label) - 1)
        frac = (self.value - self.min) / (self.max - self.min)
        pos = round(frac * (w - 1))
        fill = th.muted if self.disabled else (th.accent if self.focused else th.text)
        s.text(0, 0, "━" * pos, fill)
        s.text(pos, 0, "●", fill + Style.parse("bold"))
        s.text(pos + 1, 0, "─" * (w - pos - 1), th.muted)
        s.text(w + 1, 0, label, fill)
        ax, ay = s.to_abs(0, 0)
        self._track = Rect(ax, ay, w, 1)
