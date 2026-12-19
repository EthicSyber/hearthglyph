"""Smaller widgets: collapsible sections, breadcrumbs, a number box, a combo box that
suggests as you type, a multi-select list, a list to sort by dragging and toggle-button groups.

They follow the other controls: options are strings or ``(label, value)`` pairs, ``value``
holds what's chosen, ``on_change`` is told when it changes, keys work while ``focused`` and
clicks wherever they were drawn. In a :class:`~hearthglyph.term.widgets.containers.FocusGroup`
or a ``Form``, tab moves between them; the combo box's suggestions are drawn by
``draw_overlays`` like a ``Select``'s list.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from ...errors import HearthIndexError, HearthValueError
from ..buffer import Surface
from ..keys import Key, Mouse, Paste
from ..layout import Rect
from ..width import display_width, truncate
from .basic import T, TextInput, Widget, scrollbar


def _options(options: Iterable[Any], what: str) -> list[tuple[str, Any]]:
    out = [(o, o) if isinstance(o, str) else (str(o[0]), o[1]) for o in options]
    if not out:
        raise HearthValueError(f"{what} needs at least one option")
    return out


# ------------------------------------------------------------------ accordion
@dataclass(eq=False)
class Fold:
    """One section of an :class:`Accordion`: a ``title``, its ``content`` (text, or a widget),
    how many rows it takes open (``height``; text takes as many as it has lines), and whether
    it starts ``open``."""
    title: str
    content: Any = ""
    height: int | None = None
    open: bool = False

    def rows(self) -> int:
        """How many rows its content takes when open."""
        if self.height is not None:
            return max(1, self.height)
        if isinstance(self.content, str):
            return max(1, len(self.content.split("\n")))
        return 4


class Accordion(Widget):
    """Sections that open and close under their titles.

    :param folds: the :class:`Fold`\\s (or ``(title, content)`` pairs)
    :param single: opening one closes the others
    """
    can_focus = True

    def __init__(self, folds: Sequence[Any], single: bool = False, on_change: Callable[[int, bool], Any] | None = None):
        super().__init__()
        self.folds = [f if isinstance(f, Fold) else Fold(*f) for f in folds]
        if not self.folds:
            raise HearthValueError("an accordion needs at least one section")
        self.single = single
        self.on_change = on_change
        self.cursor = 0
        self._heads: list[Rect] = []
        if single:
            first = next((i for i, f in enumerate(self.folds) if f.open), None)
            for i, f in enumerate(self.folds):
                f.open = i == first

    def toggle(self, i: int, open: bool | None = None) -> None:
        """Open or close section ``i`` (flip it, unless ``open`` says which)."""
        if not 0 <= i < len(self.folds):
            raise HearthIndexError(f"section {i} out of range (0-{len(self.folds) - 1})")
        f = self.folds[i]
        want = (not f.open) if open is None else open
        if want and self.single:
            for g in self.folds:
                g.open = False
        f.open = want
        if self.on_change:
            self.on_change(i, want)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            if ev.action == "press":
                for i, r in enumerate(self._heads):
                    if r.contains(ev.x, ev.y):
                        self.cursor = i
                        self.toggle(i)
                        return True
            for f in self.folds:                          # clicks inside open content
                if f.open and isinstance(f.content, Widget) and f.content.handle(ev):
                    return True
            return False
        if not (self.focused and isinstance(ev, Key)):
            return False
        if ev in ("up", "k"):
            self.cursor = (self.cursor - 1) % len(self.folds)
        elif ev in ("down", "j"):
            self.cursor = (self.cursor + 1) % len(self.folds)
        elif ev in ("space", "enter"):
            self.toggle(self.cursor)
        elif ev in ("right", "l"):
            self.toggle(self.cursor, True)
        elif ev in ("left", "h"):
            self.toggle(self.cursor, False)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        self._heads = []
        y = 0
        for i, f in enumerate(self.folds):
            if y >= s.height:
                break
            sel = self.focused and i == self.cursor
            st = th.muted if self.disabled else (th.highlight if sel else th.title)
            s.text(0, y, " " * s.width, st if sel else th.base)
            s.text(0, y, f"{'▾' if f.open else '▸'} {truncate(f.title, max(0, s.width - 2))}", st)
            ax, ay = s.to_abs(0, y)
            self._heads.append(Rect(ax, ay, s.width, 1))
            y += 1
            if f.open:
                h = min(f.rows(), max(0, s.height - y))
                if h <= 0:
                    continue
                body = s.sub(2, y, max(0, s.width - 2), h)
                if isinstance(f.content, str):
                    for n, line in enumerate(f.content.split("\n")[:h]):
                        body.text(0, n, truncate(line, body.width), th.text)
                elif hasattr(f.content, "draw"):
                    f.content.draw(body)
                y += h


# ---------------------------------------------------------------- breadcrumbs
class Breadcrumbs(Widget):
    """Where you are, a step at a time (``Home › Docs › API``); click a step (or choose it
    with ←→ and enter) to go back to it. Too long for its room, the first steps give way to …

    :param parts: the steps, strings or ``(label, value)`` pairs, first to last
    :param on_pick: called with the step's index and value when one is chosen
    """
    can_focus = True

    def __init__(self, parts: Iterable[Any] = (), on_pick: Callable[[int, Any], Any] | None = None,
                 separator: str = " › "):
        super().__init__()
        self.parts = [(p, p) if isinstance(p, str) else (str(p[0]), p[1]) for p in parts]
        self.on_pick = on_pick
        self.separator = separator
        self.cursor = max(0, len(self.parts) - 1)
        self._spots: list[tuple[Rect, int]] = []

    @property
    def value(self) -> Any:
        """The last step's value (where you are), or None."""
        return self.parts[-1][1] if self.parts else None

    def push(self, label: str, value: Any = None) -> None:
        """Go a step further."""
        self.parts.append((label, label if value is None else value))
        self.cursor = len(self.parts) - 1

    def pick(self, i: int) -> None:
        """Go back to step ``i`` (the steps after it go)."""
        if not 0 <= i < len(self.parts):
            raise HearthIndexError(f"step {i} out of range (0-{len(self.parts) - 1})")
        del self.parts[i + 1:]
        self.cursor = i
        if self.on_pick:
            self.on_pick(i, self.parts[i][1])

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            if ev.action == "press":
                for r, i in self._spots:
                    if r.contains(ev.x, ev.y):
                        self.pick(i)
                        return True
            return False
        if not (self.focused and isinstance(ev, Key)) or not self.parts:
            return False
        if ev in ("left", "h"):
            self.cursor = max(0, self.cursor - 1)
        elif ev in ("right", "l"):
            self.cursor = min(len(self.parts) - 1, self.cursor + 1)
        elif ev in ("enter", "space"):
            self.pick(self.cursor)
        elif ev == "backspace" and len(self.parts) > 1:
            self.pick(len(self.parts) - 2)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        self._spots = []
        sep = self.separator
        start = 0                                          # drop steps from the left until it fits
        while start < len(self.parts) - 1:
            shown = (["…"] if start else []) + [p[0] for p in self.parts[start:]]
            if display_width(sep.join(shown)) <= s.width:
                break
            start += 1
        x = 0
        if start:
            x = s.text(x, 0, "…" + sep, th.muted)
        for i in range(start, len(self.parts)):
            label = self.parts[i][0]
            last = i == len(self.parts) - 1
            sel = self.focused and i == self.cursor
            st = th.highlight if sel else (th.title if last else th.accent)
            ax, ay = s.to_abs(x, 0)
            x2 = s.text(x, 0, truncate(label, max(1, s.width - x)), st)
            self._spots.append((Rect(ax, ay, x2 - x, 1), i))
            x = x2
            if not last:
                x = s.text(x, 0, sep, th.muted)
            if x >= s.width:
                break


# ----------------------------------------------------------------- number box
class NumberBox(Widget):
    """A number with − and + buttons: ↑↓ (or + and −, or the wheel) change it by ``step``,
    pgup/pgdn by ten steps, home/end go to ``low``/``high``; type digits to enter one (enter
    keeps it, esc puts it back).

    :param decimals: how many places after the point (0: whole numbers)
    """
    can_focus = True

    def __init__(self, value: float = 0, low: float | None = None, high: float | None = None, step: float = 1,
                 decimals: int = 0, on_change: Callable[[float], Any] | None = None, unit: str = ""):
        super().__init__()
        if step <= 0:
            raise HearthValueError("step must be more than 0", value=step)
        if low is not None and high is not None and low > high:
            raise HearthValueError("low is more than high", value=(low, high))
        self.low, self.high, self.step, self.decimals = low, high, step, decimals
        self.on_change = on_change
        self.unit = unit
        self._value = self._fit(value)
        self.typing: str | None = None
        self._minus: Rect | None = None
        self._plus: Rect | None = None

    def _fit(self, v: float) -> float:
        if self.low is not None:
            v = max(self.low, v)
        if self.high is not None:
            v = min(self.high, v)
        v = round(v, self.decimals)
        return int(v) if self.decimals == 0 else v

    @property
    def value(self) -> float:
        """The number."""
        return self._value

    @value.setter
    def value(self, v: float) -> None:
        """Set it (kept within ``low`` and ``high``, rounded to ``decimals``)."""
        new = self._fit(v)
        changed = new != self._value
        self._value = new
        if changed and self.on_change:
            self.on_change(new)

    def nudge(self, steps: float) -> None:
        """Change it by so many steps."""
        self.value = self._value + steps * self.step

    @property
    def text(self) -> str:
        """The number as it's shown."""
        if self.typing is not None:
            return self.typing
        return f"{self._value:.{self.decimals}f}" if self.decimals else str(int(self._value))

    def _commit(self) -> None:
        t, self.typing = self.typing, None
        try:
            self.value = float(t) if t not in (None, "", "-", ".", "-.") else self._value
        except ValueError:
            pass

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            if not self.contains(ev.x, ev.y):
                return False
            if ev.action == "scroll_up":
                self.nudge(1)
            elif ev.action == "scroll_down":
                self.nudge(-1)
            elif ev.action == "press":
                if self._minus and self._minus.contains(ev.x, ev.y):
                    self.nudge(-1)
                elif self._plus and self._plus.contains(ev.x, ev.y):
                    self.nudge(1)
            return True
        if not (self.focused and isinstance(ev, Key)):
            return False
        k = str(ev)
        if self.typing is not None:
            if k == "enter" or k == "tab":
                self._commit()
                return k == "enter"
            if k == "escape":
                self.typing = None
                return True
            if k == "backspace":
                self.typing = self.typing[:-1]
                return True
        if len(k) == 1 and (k.isdigit() or (k == "." and self.decimals) or (k == "-" and self.typing == "")):
            self.typing = (self.typing or "") + k
            return True
        steps = {"up": 1, "down": -1, "+": 1, "=": 1, "-": -1, "pageup": 10, "pagedown": -10}
        if k in steps:
            self.typing = None
            self.nudge(steps[k])
        elif k == "home" and self.low is not None:
            self.value = self.low
        elif k == "end" and self.high is not None:
            self.value = self.high
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        st = th.muted if self.disabled else (th.highlight if self.focused else th.text)
        btn = th.muted if self.disabled else th.accent
        text = self.text + (" " + self.unit if self.unit and self.typing is None else "")
        width = max(display_width(text) + 2, s.width - 6)
        x = s.text(0, 0, "[−]", btn)
        self._minus = Rect(*s.to_abs(0, 0), 3, 1)
        s.text(x, 0, " " * width, st)
        s.text(x + max(1, width - 1 - display_width(text)), 0, truncate(text, width - 1), st)
        if self.typing is not None:
            s.text(x + width - 1, 0, "▏", st)
        x += width
        s.text(x, 0, "[+]", btn)
        self._plus = Rect(*s.to_abs(x, 0), 3, 1)


# ------------------------------------------------------------------ combo box
class ComboBox(Widget):
    """A text box that suggests as you type: the options that match are listed under it
    (best first); ↑↓ choose one, enter or tab takes it, esc closes the list.

    :param options: what it suggests (strings or ``(label, value)`` pairs)
    :param free: anything typed is allowed (False: only the options; anything else goes back
        to the last good one when you leave it)
    :param on_pick: called with the value when a suggestion is taken
    """
    can_focus = True

    def __init__(self, options: Iterable[Any], value: str = "", placeholder: str = "", free: bool = True,
                 on_change: Callable[[str], Any] | None = None, on_pick: Callable[[Any], Any] | None = None,
                 max_visible: int = 6):
        super().__init__()
        self.options = _options(options, "a combo box")
        self.free = free
        self.on_pick = on_pick
        self.max_visible = max_visible
        self.input = TextInput(value, placeholder=placeholder, on_change=self._typed)
        self._on_change = on_change
        self.open = False
        self.matches: list[tuple[str, Any]] = []
        self.cursor = 0
        self._overlay: Rect | None = None
        self._good = value if (free or value in [o[0] for o in self.options]) else ""

    @property
    def value(self) -> str:
        """What's in the box."""
        return self.input.value

    @value.setter
    def value(self, v: str) -> None:
        """Put text in the box."""
        self.input.value = str(v)
        self.input.cursor = len(self.input.value)

    def _typed(self, text: str) -> None:
        self._match(text)
        self.open = bool(self.matches) and self.focused
        if self._on_change:
            self._on_change(text)

    def _match(self, text: str) -> None:
        from ..fuzzy import fuzzy_filter
        self.matches = [o for o, _score, _pos in fuzzy_filter(text, self.options, key=lambda o: o[0])]
        self.cursor = 0

    def take(self, i: int) -> None:
        """Take suggestion ``i`` (of those showing)."""
        if not 0 <= i < len(self.matches):
            raise HearthIndexError(f"suggestion {i} out of range (0-{len(self.matches) - 1})")
        label, value = self.matches[i]
        self.input.value = label
        self.input.cursor = len(label)
        self._good = label
        self.open = False
        if self._on_change:
            self._on_change(label)
        if self.on_pick:
            self.on_pick(value)

    def leave(self) -> None:
        """What happens as focus moves away: close the list, and if only the options are
        allowed, put back the last good one."""
        self.open = False
        if not self.free and self.input.value not in [o[0] for o in self.options]:
            self.input.value = self._good
            self.input.cursor = len(self._good)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            if self.open and self._overlay and self._overlay.contains(ev.x, ev.y):
                if ev.action == "press":
                    self.take(self._top + ev.y - self._overlay.y)
                return True
            if ev.action == "press" and self.open and not self.contains(ev.x, ev.y):
                self.leave()
                return False
            if self.contains(ev.x, ev.y) and ev.action == "press":
                self._match(self.input.value)
                self.open = not self.open and bool(self.matches)
                return True
            return False
        if not self.focused:
            if self.open:
                self.leave()
            return False
        if isinstance(ev, Key):
            k = str(ev)
            if self.open and k in ("down", "up"):
                self.cursor = (self.cursor + (1 if k == "down" else -1)) % max(1, len(self.matches))
                return True
            if k == "down" and not self.open:
                self._match(self.input.value)
                self.open = bool(self.matches)
                return True
            if self.open and k in ("enter", "tab") and self.matches:
                self.take(self.cursor)
                return True
            if self.open and k == "escape":
                self.open = False
                return True
            if k == "tab":
                self.leave()
                return False
            if k == "enter" and not self.free and self.input.value not in [o[0] for o in self.options]:
                self.leave()
                return True
        self.input.focused = True
        return self.input.handle(ev) if isinstance(ev, (Key, Paste)) else False

    _top = 0

    def draw(self, s: Surface) -> None:
        super().draw(s)
        if not self.focused and self.open:
            self.leave()
        th = T()
        self.input.focused = self.focused
        self.input.draw(s.sub(0, 0, max(1, s.width - 2), 1))
        s.text(s.width - 1, 0, "▴" if self.open else "▾", th.muted if self.disabled else th.accent)

    def draw_overlay(self, screen: Surface) -> None:
        """Draw the suggestions under the box (call after drawing everything else)."""
        if not self.open or not self.matches or self._surface is None:
            self._overlay = None
            return
        th = T()
        r = self._surface.rect
        h = min(len(self.matches), self.max_visible)
        y = r.y + 1 if r.y + 1 + h <= screen.height else max(0, r.y - h)
        self._overlay = Rect(r.x, y, r.w, h)
        if self.cursor < self._top:
            self._top = self.cursor
        elif self.cursor >= self._top + h:
            self._top = self.cursor - h + 1
        self._top = max(0, min(self._top, len(self.matches) - h))
        s = screen.sub(self._overlay)
        s.fill(" ", th.panel)
        for i in range(h):
            n = self._top + i
            st = th.highlight if n == self.cursor else th.text
            s.fill(" ", st, Rect(0, i, s.width, 1))
            s.text(1, i, truncate(self.matches[n][0], max(0, s.width - 2)), st)
        scrollbar(s, s.width - 1, 0, h, self._top, h, len(self.matches))


# --------------------------------------------------------------- multi-select
class MultiSelect(Widget):
    """A list of choices, any number of them ticked: ↑↓ move, space ticks or unticks,
    ``a`` ticks them all (or none, if all are), a click ticks the one clicked.

    ``value`` is the ticked values, in the options' order.
    """
    can_focus = True

    def __init__(self, options: Iterable[Any], values: Iterable[Any] = (),
                 on_change: Callable[[list], Any] | None = None):
        super().__init__()
        self.options = _options(options, "a multi-select")
        known = [v for _, v in self.options]
        values = list(values)
        for v in values:
            if v not in known:
                raise HearthValueError(f"{v!r} is not one of the options", value=v)
        self.ticked = {known.index(v) for v in values}
        self.on_change = on_change
        self.cursor = 0
        self.top = 0
        self._rows: Rect | None = None

    @property
    def value(self) -> list:
        """The ticked values."""
        return [v for i, (_, v) in enumerate(self.options) if i in self.ticked]

    def tick(self, i: int, on: bool | None = None) -> None:
        """Tick or untick option ``i`` (flip it, unless ``on`` says which)."""
        if not 0 <= i < len(self.options):
            raise HearthIndexError(f"option {i} out of range (0-{len(self.options) - 1})")
        want = (i not in self.ticked) if on is None else on
        before = set(self.ticked)
        (self.ticked.add if want else self.ticked.discard)(i)
        if self.ticked != before and self.on_change:
            self.on_change(self.value)

    def all(self, on: bool = True) -> None:
        """Tick every option (or none)."""
        before = set(self.ticked)
        self.ticked = set(range(len(self.options))) if on else set()
        if self.ticked != before and self.on_change:
            self.on_change(self.value)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            r = self._rows
            if r is None or not r.contains(ev.x, ev.y):
                return False
            if ev.action == "scroll_up":
                self.top = max(0, self.top - 1)
            elif ev.action == "scroll_down":
                self.top = min(max(0, len(self.options) - r.h), self.top + 1)
            elif ev.action == "press":
                i = self.top + ev.y - r.y
                if 0 <= i < len(self.options):
                    self.cursor = i
                    self.tick(i)
            return True
        if not (self.focused and isinstance(ev, Key)):
            return False
        if ev in ("up", "k"):
            self.cursor = max(0, self.cursor - 1)
        elif ev in ("down", "j"):
            self.cursor = min(len(self.options) - 1, self.cursor + 1)
        elif ev in ("space", "enter"):
            self.tick(self.cursor)
        elif ev == "a":
            self.all(len(self.ticked) < len(self.options))
        elif ev == "home":
            self.cursor = 0
        elif ev == "end":
            self.cursor = len(self.options) - 1
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        h = max(1, s.height)
        if self.cursor < self.top:
            self.top = self.cursor
        elif self.cursor >= self.top + h:
            self.top = self.cursor - h + 1
        self._rows = Rect(*s.to_abs(0, 0), s.width, h)
        for row in range(h):
            i = self.top + row
            if i >= len(self.options):
                break
            on = i in self.ticked
            sel = self.focused and i == self.cursor
            st = th.muted if self.disabled else (th.highlight if sel else th.text)
            s.text(0, row, " " * max(0, s.width - 1), st)
            s.text(0, row, "[✓]" if on else "[ ]", st if sel else (th.accent if on else th.muted))
            s.text(4, row, truncate(self.options[i][0], max(0, s.width - 6)), st)
        scrollbar(s, s.width - 1, 0, h, self.top, h, len(self.options))


# --------------------------------------------------------------- sortable list
class SortableList(Widget):
    """A list whose items can be put in order: drag one to where it should go (with a
    ``DragDrop`` in front), or shift+↑↓ (also ``[`` and ``]``) moves the chosen one. Lists that
    share a ``group`` take each other's items, like the columns of a task board.

    ``items`` is any objects, shown by ``label(item)`` (``str`` by default); ``index`` is the
    chosen one. ``on_change(items)`` is told after every reorder, arrival or departure, and
    ``on_pick(item)`` after enter.
    """
    can_focus = True

    def __init__(self, items: Iterable[Any] = (), group: str | None = None,
                 label: Callable[[Any], str] = str, on_change: Callable[[list], Any] | None = None,
                 on_pick: Callable[[Any], Any] | None = None, empty: str = "(nothing here)"):
        super().__init__()
        self.items = list(items)
        self.group = group
        self.label = label
        self.on_change = on_change
        self.on_pick = on_pick
        self.empty = empty
        self.index = 0
        self.top = 0
        self._rows: Rect | None = None

    @property
    def value(self) -> list:
        """The items, in order."""
        return list(self.items)

    @property
    def current(self) -> Any:
        """The chosen item (None when the list is empty)."""
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    def _changed(self) -> None:
        if self.on_change:
            self.on_change(list(self.items))

    def move(self, i: int, to: int) -> None:
        """Move item ``i`` so it ends up at position ``to``; it stays chosen."""
        if not 0 <= i < len(self.items):
            raise HearthIndexError(f"item {i} out of range (0-{len(self.items) - 1})")
        to = max(0, min(int(to), len(self.items) - 1))
        if to != i:
            self.items.insert(to, self.items.pop(i))
            self._changed()
        self.index = to

    def insert(self, item: Any, at: int | None = None) -> None:
        """Add ``item`` at position ``at`` (the end when left out) and choose it."""
        at = len(self.items) if at is None else max(0, min(int(at), len(self.items)))
        self.items.insert(at, item)
        self.index = at
        self._changed()

    def remove(self, i: int) -> Any:
        """Take item ``i`` out and give it back."""
        if not 0 <= i < len(self.items):
            raise HearthIndexError(f"item {i} out of range (0-{len(self.items) - 1})")
        item = self.items.pop(i)
        if self.index > i or self.index >= len(self.items):
            self.index = max(0, self.index - 1)
        self._changed()
        return item

    def _row_at(self, y: int) -> int | None:
        r = self._rows
        if r is None:
            return None
        return self.top + y - r.y

    # -------------------------------------------------------- drag and drop
    def drag_from(self, x: int, y: int):
        """A press on an item can drag it (see ``hearthglyph.term.dragdrop``)."""
        r = self._rows
        if r is None or not r.contains(x, y):
            return None
        i = self._row_at(y)
        if i is None or not 0 <= i < len(self.items):
            return None
        from ..dragdrop import DragData
        return DragData("item", self.items[i], label=self.label(self.items[i]), source=self,
                        extra={"index": i, "group": self.group})

    def drop_accepts(self, data) -> bool:
        if data.kind != "item":
            return False
        return data.source is self or (self.group is not None and data.extra.get("group") == self.group)

    def drop_at(self, y: int) -> int:
        """Where a drop at screen row ``y`` would put an item."""
        i = self._row_at(y)
        return len(self.items) if i is None else max(0, min(i, len(self.items)))

    def drop(self, data, x: int, y: int) -> bool:
        """Put the dragged item where it was let go."""
        if not self.drop_accepts(data):
            return False
        at = self.drop_at(y)
        if data.source is self:
            i = data.extra.get("index", -1)
            if not (0 <= i < len(self.items) and self.items[i] is data.value):
                return False
            self.move(i, at - 1 if at > i else at)
        else:
            self.insert(data.value, at)
        return True

    def drag_done(self, data, target) -> None:
        """The item went to another list: let it go here. (Dropped on something else, a text
        editor say, it's only copied there, and stays.)"""
        if not isinstance(target, SortableList):
            return
        i = data.extra.get("index", -1)
        if 0 <= i < len(self.items) and self.items[i] is data.value:
            self.remove(i)

    # --------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            r = self._rows
            if r is None or not r.contains(ev.x, ev.y):
                return False
            if ev.action == "scroll_up":
                self.top = max(0, self.top - 1)
            elif ev.action == "scroll_down":
                self.top = min(max(0, len(self.items) - r.h), self.top + 1)
            elif ev.action == "press":
                i = self._row_at(ev.y)
                if i is not None and 0 <= i < len(self.items):
                    self.index = i
            return True
        if not (self.focused and isinstance(ev, Key)) or not self.items:
            return False
        n = len(self.items)
        k = str(ev)
        if k in ("up", "k"):
            self.index = max(0, self.index - 1)
        elif k in ("down", "j"):
            self.index = min(n - 1, self.index + 1)
        elif k == "home":
            self.index = 0
        elif k == "end":
            self.index = n - 1
        elif k in ("shift+up", "["):
            self.move(self.index, self.index - 1)
        elif k in ("shift+down", "]"):
            self.move(self.index, self.index + 1)
        elif k == "enter" and self.on_pick:
            self.on_pick(self.items[self.index])
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        h = max(1, s.height)
        self.index = max(0, min(self.index, len(self.items) - 1))
        if self.index < self.top:
            self.top = self.index
        elif self.index >= self.top + h:
            self.top = self.index - h + 1
        self._rows = Rect(*s.to_abs(0, 0), s.width, h)
        rows: list[Any] = list(range(len(self.items)))
        gap = None
        if self.drop_hover is not None:                       # open a gap where it would land
            gap = self.drop_at(self.drop_hover[2])
            rows.insert(gap, None)
        if not self.items and gap is None:
            s.text(1, 0, truncate(self.empty, max(0, s.width - 2)), th.muted)
            return
        w = max(0, s.width - 1)
        for row in range(h):
            k = self.top + row
            if k >= len(rows):
                break
            i = rows[k]
            if i is None:
                s.text(0, row, "▸" + "╌" * max(0, w - 1), th.accent)
                continue
            chosen = i == self.index
            st = th.muted if self.disabled else (th.highlight if chosen and self.focused else
                                                 th.highlight_dim if chosen else th.text)
            s.text(0, row, " " * w, st)
            s.text(1, row, truncate(self.label(self.items[i]), max(0, w - 2)), st)
        scrollbar(s, s.width - 1, 0, h, self.top, h, len(rows))


# --------------------------------------------------------------- toggle group
class ToggleGroup(Widget):
    """A row of buttons that stay pressed: one at a time (``multiple=False``, like a radio
    group) or any number (Bold, Italic, Underline). ←→ move, space or enter presses, a click
    presses the one clicked.

    ``value`` is the pressed value (or None), or with ``multiple`` the pressed values in order.
    """
    can_focus = True

    def __init__(self, options: Iterable[Any], value: Any = None, multiple: bool = False,
                 on_change: Callable[[Any], Any] | None = None, allow_none: bool = False):
        super().__init__()
        self.options = _options(options, "a toggle group")
        self.multiple = multiple
        self.allow_none = allow_none
        self.on_change = on_change
        known = [v for _, v in self.options]
        if multiple:
            vals = list(value or ())
            for v in vals:
                if v not in known:
                    raise HearthValueError(f"{v!r} is not one of the options", value=v)
            self.pressed = {known.index(v) for v in vals}
        else:
            if value is not None and value not in known:
                raise HearthValueError(f"{value!r} is not one of the options", value=value)
            self.pressed = {known.index(value)} if value is not None else (set() if allow_none else {0})
        self.cursor = min(self.pressed) if self.pressed else 0
        self._spots: list[Rect] = []

    @property
    def value(self) -> Any:
        """The pressed value (or values, with ``multiple``)."""
        vals = [v for i, (_, v) in enumerate(self.options) if i in self.pressed]
        if self.multiple:
            return vals
        return vals[0] if vals else None

    def press(self, i: int) -> None:
        """Press button ``i`` (with ``multiple``, or ``allow_none``, pressing a pressed one
        lets it up)."""
        if not 0 <= i < len(self.options):
            raise HearthIndexError(f"button {i} out of range (0-{len(self.options) - 1})")
        before = set(self.pressed)
        if self.multiple:
            self.pressed ^= {i}
        elif i in self.pressed and self.allow_none:
            self.pressed = set()
        else:
            self.pressed = {i}
        self.cursor = i
        if self.pressed != before and self.on_change:
            self.on_change(self.value)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            if ev.action == "press":
                for i, r in enumerate(self._spots):
                    if r.contains(ev.x, ev.y):
                        self.press(i)
                        return True
            return False
        if not (self.focused and isinstance(ev, Key)):
            return False
        if ev in ("left", "h"):
            self.cursor = (self.cursor - 1) % len(self.options)
        elif ev in ("right", "l"):
            self.cursor = (self.cursor + 1) % len(self.options)
        elif ev in ("space", "enter"):
            self.press(self.cursor)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        self._spots = []
        x = 0
        for i, (label, _) in enumerate(self.options):
            if i:
                x = s.text(x, 0, "│", th.border)
            on = i in self.pressed
            if self.disabled:
                st = th.muted
            elif on:
                st = th.highlight
            else:
                st = th.highlight_dim
            if self.focused and i == self.cursor:
                st = st + "underline bold"
            text = f" {label} "
            ax, ay = s.to_abs(x, 0)
            x2 = s.text(x, 0, text, st)
            self._spots.append(Rect(ax, ay, x2 - x, 1))
            x = x2
            if x >= s.width:
                break


__all__ = ["Accordion", "Fold", "Breadcrumbs", "NumberBox", "ComboBox", "MultiSelect", "SortableList",
           "ToggleGroup"]
