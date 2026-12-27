"""Reusable widgets. Each widget draws into a :class:`Surface` you give it and
handles :mod:`keys` events; mouse events are hit-tested against the surface the
widget was last drawn into, so clicking and scrolling work automatically."""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from ..theme import current as _current_theme
from ..buffer import Surface
from ..words import translated
from ..color import Style, style as to_style
from ..keys import SHIFT, Key, Mouse, Paste
from ..layout import Rect
from ..markup import length as mlen, strip as mstrip
from ..width import display_width, graphemes, truncate, wrap as wrap_plain

UP_KEYS = ("up", "k", "w", "ctrl+p")
DOWN_KEYS = ("down", "j", "s", "ctrl+n")
SELECT_KEYS = ("enter", "space")


def T():
    return _current_theme()


class Widget:
    """Base for every widget. Widgets draw into whatever Surface they're given and
    remember it, so mouse events can be hit-tested against the last draw.

    Subclasses should call ``super().draw(s)`` at the start of ``draw``. The
    class-level defaults below mean a subclass that skips ``super().__init__()``
    still works."""
    can_focus = False
    focused = False
    disabled = False
    drop_hover = None
    """Set by a ``DragDrop`` to ``(data, x, y)`` while a drop here would land (else None)."""
    _surface: "Surface | None" = None

    def __init__(self):
        self._surface: Surface | None = None
        self.focused = False
        self.disabled = False

    @property
    def rect(self) -> Rect | None:
        """Absolute screen rect of the last draw (None before the first draw)."""
        return self._surface.rect if self._surface else None

    def contains(self, x: int, y: int) -> bool:
        """True if the absolute point is inside the last draw."""
        return self._surface is not None and self._surface.hit(x, y)

    def handle(self, ev) -> bool:
        """Handle an event; return True if it was used."""
        return False

    def draw(self, s: Surface) -> None:
        """Draw into ``s`` (and remember it for mouse hit-testing)."""
        self._surface = s

    def _local_mouse(self, ev: Mouse) -> tuple[int, int] | None:
        s = self._surface
        if s is None or not s.hit(ev.x, ev.y):
            return None
        return s.to_local(ev.x, ev.y)


# --------------------------------------------------------------------- gauge
EIGHTHS = " ▏▎▍▌▋▊▉█"


def gauge(s: Surface, x: int, y: int, width: int, value: float, maximum: float,
          fill: "Style | str | None" = None, empty: "Style | str | None" = None,
          label: str | None = None, label_style: "Style | str | None" = None) -> None:
    """Smooth horizontal bar with 1/8-cell precision, optional centred label."""
    if width <= 0:
        return
    frac = 0.0 if maximum <= 0 else max(0.0, min(1.0, value / maximum))
    fst = to_style(fill or T().good)
    est = to_style(empty or T().gauge_bg)
    eighths = round(frac * width * 8)
    full, part = divmod(eighths, 8)
    bar = "█" * full + (EIGHTHS[part] if part and full < width else "")
    s.text(x, y, "█" * width, Style(fg=est.fg))
    s.text(x, y, bar, Style(fg=fst.fg, bg=est.fg))
    if label:
        lx = x + max(0, (width - display_width(label)) // 2)
        for i, ch in enumerate(graphemes(label)):
            cx = lx + i
            if cx >= x + width:
                break
            on_bar = cx - x < full
            bg = fst.fg if on_bar else est.fg
            s.text(cx, y, ch, to_style(label_style or "bold #15110f" if on_bar else T().text) + Style(bg=bg))


def scrollbar(s: Surface, x: int, y: int, height: int, offset: int, visible: int, total: int) -> None:
    """Draw a vertical scrollbar for ``visible`` of ``total`` rows scrolled to ``offset``."""
    if total <= visible or height <= 0:
        return
    thumb = max(1, round(height * visible / total))
    top = round((height - thumb) * offset / max(1, total - visible))
    for i in range(height):
        s.text(x, y + i, "┃" if top <= i < top + thumb else "│",
               T().accent if top <= i < top + thumb else T().muted)


# ---------------------------------------------------------------------- menu
@dataclass
class MenuItem:
    label: str
    value: Any = None
    enabled: bool = True
    hint: str = ""
    hotkey: str | None = None


class Menu(Widget):
    """Scrollable selection list with keyboard, number-key, hotkey and mouse support.

    ``on_select(item)`` is called when an item is chosen; ``on_change(item)`` when
    the highlight moves (useful for previews)."""

    can_focus = True

    def __init__(self, items: Iterable["MenuItem | str | tuple"] = (), on_select: Callable | None = None,
                 on_change: Callable | None = None, wrap: bool = True, numbered: bool = False,
                 marker: str = "▶ ", show_hints: bool = True):
        super().__init__()
        self.items: list[MenuItem] = []
        self.index = 0
        self.offset = 0
        self.on_select = on_select
        self.on_change = on_change
        self.wrap = wrap
        self.numbered = numbered
        self.marker = marker
        self.show_hints = show_hints
        self.set_items(items)

    def set_items(self, items: Iterable["MenuItem | str | tuple"], keep: bool = False) -> None:
        """Replace the items (``keep=True`` keeps the highlighted value if it still exists)."""
        old = self.current.value if keep and self.items else None
        self.items = [self._coerce(i) for i in items]
        if keep and old is not None:
            for n, it in enumerate(self.items):
                if it.value == old:
                    self.index = n
                    break
        self.index = min(self.index if keep else 0, max(0, len(self.items) - 1))
        if not keep:
            self.offset = 0
        self._skip_disabled(1)

    @staticmethod
    def _coerce(item) -> MenuItem:
        if isinstance(item, MenuItem):
            return item
        if isinstance(item, tuple):
            return MenuItem(*item)
        return MenuItem(str(item), item)

    @property
    def current(self) -> MenuItem | None:
        """The highlighted item (or None)."""
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    def _skip_disabled(self, step: int) -> None:
        if not self.items or any(i.enabled for i in self.items) is False:
            return
        for _ in range(len(self.items)):
            if self.items[self.index].enabled:
                return
            self.index = (self.index + step) % len(self.items)

    def move(self, step: int) -> None:
        """Move the highlight by ``step`` items, skipping disabled ones."""
        if not self.items:
            return
        old = self.index
        n = len(self.items)
        i = self.index
        for _ in range(n):
            i += step
            if self.wrap:
                i %= n
            else:
                i = max(0, min(n - 1, i))
            if self.items[i].enabled:
                break
        self.index = i
        if self.index != old:
            _ui_sound("blip")
            if self.on_change:
                self.on_change(self.current)

    def select(self) -> None:
        """Activate the highlighted item."""
        it = self.current
        if it and it.enabled and self.on_select:
            _ui_sound("select")
            self.on_select(it)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            pos = self._local_mouse(ev)
            if pos is None:
                return False
            if ev.action == "scroll_up":
                self.move(-1)
                return True
            if ev.action == "scroll_down":
                self.move(1)
                return True
            row = pos[1] - self._top_pad + self.offset
            if ev.action in ("press", "move", "drag") and 0 <= row < len(self.items) and self.items[row].enabled:
                changed = row != self.index
                self.index = row
                if changed and self.on_change:
                    self.on_change(self.current)
                if ev.action == "press" and ev.button == "left":
                    self.select()
                return True
            return False
        if not isinstance(ev, Key):
            return False
        if getattr(self, "_group", None) is not None and not self.focused:
            return False  # inside a FocusGroup, keys only reach the focused widget
        for n, it in enumerate(self.items):  # explicit hotkeys win over navigation keys
            if it.enabled and it.hotkey and ev == it.hotkey:
                self.index = n
                self.select()
                return True
        if ev in UP_KEYS:
            self.move(-1)
        elif ev in DOWN_KEYS:
            self.move(1)
        elif ev == "home":
            self.index = 0
            self.move(0) if self.items and self.items[0].enabled else self.move(1)
        elif ev == "end":
            self.index = len(self.items) - 1
            self._skip_disabled(-1)
        elif ev == "pageup":
            self.move(-max(1, self._visible - 1))
        elif ev == "pagedown":
            self.move(max(1, self._visible - 1))
        elif ev in SELECT_KEYS:
            self.select()
        else:
            if self.numbered and ev.text.isdigit() and ev.text != "0":
                n = int(ev.text) - 1
                if n < len(self.items) and self.items[n].enabled:
                    self.index = n
                    self.select()
                    return True
            return False
        return True

    _visible = 1
    _top_pad = 0

    def draw(self, s: Surface) -> None:
        super().draw(s)
        h = s.height
        self._visible = max(1, h)
        if self.index < self.offset:
            self.offset = self.index
        elif self.index >= self.offset + h:
            self.offset = self.index - h + 1
        self.offset = max(0, min(self.offset, max(0, len(self.items) - h)))
        sb = len(self.items) > h
        width = s.width - (1 if sb else 0)
        mw = display_width(self.marker)
        for row in range(h):
            n = self.offset + row
            if n >= len(self.items):
                break
            it = self.items[n]
            sel = n == self.index
            st = T().highlight if sel else (T().text if it.enabled else T().muted)
            if sel:
                s.fill(" ", st, Rect(0, row, width, 1))
            label = translated(it.label)
            hint = translated(it.hint) if it.hint else it.hint
            prefix = (self.marker if sel else " " * mw)
            if self.numbered:  # 1-9 are also quick-select keys
                prefix += f"{n + 1:>{len(str(len(self.items)))}}. "
            x = s.text(0, row, prefix, st)
            if self.show_hints and hint:              # a long hint gives way to the label
                room = width - x - min(mlen(label), max(8, (width - x) // 2)) - 2
                if display_width(hint) > room:
                    hint = truncate(hint, max(0, room)) if room > 3 else ""
            hint_w = display_width(hint) + 1 if (self.show_hints and hint) else 0
            avail = width - x - hint_w
            if mlen(label) > avail:
                label = truncate(mstrip(label), max(0, avail))
                s.text(x, row, label, st)
            else:
                s.markup(x, row, label, st)
            if hint_w:
                s.text(width - hint_w + 1, row, hint, st if sel else T().muted)
        if sb:
            scrollbar(s, s.width - 1, 0, h, self.offset, h, len(self.items))


# ----------------------------------------------------------------------- log
class LogView(Widget):
    """Bottom-anchored message log with markup, wrapping and scrollback."""

    def __init__(self, maxlen: int = 500):
        super().__init__()
        self.lines: deque[str] = deque(maxlen=maxlen)
        self.scroll = 0

    def add(self, text: str) -> None:
        """Add a line (markup allowed; embedded newlines make several lines)."""
        for line in str(text).split("\n"):
            self.lines.append(line)
        self.scroll = 0

    def clear(self) -> None:
        """Remove every line."""
        self.lines.clear()
        self.scroll = 0

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and self._local_mouse(ev) is not None:
            if ev.action == "scroll_up":
                self.scroll += 1
                return True
            if ev.action == "scroll_down":
                self.scroll = max(0, self.scroll - 1)
                return True
        return False

    def draw(self, s: Surface) -> None:
        super().draw(s)
        rows: list[str] = []
        for line in self.lines:
            if mlen(line) <= s.width:
                rows.append(line)
            else:
                rows.extend(wrap_plain(mstrip(line), s.width))
        self.scroll = min(self.scroll, max(0, len(rows) - s.height))
        end = len(rows) - self.scroll
        visible = rows[max(0, end - s.height):end]
        y0 = s.height - len(visible)
        for i, line in enumerate(visible):
            age = len(visible) - i
            base = T().text if age <= 2 else T().muted
            s.markup(0, y0 + i, line, base)


# --------------------------------------------------------------------- pager
class Pager(Widget):
    """Scrollable, word-wrapped markup document (rules, help, stories).

    Lines starting with ``# `` render as headings and ``- `` as bullets."""

    can_focus = True

    def __init__(self, text: str = ""):
        super().__init__()
        self.text = text
        self.offset = 0
        self._rows: list[tuple[str, str]] = []
        self._width = -1
        self._height = 1

    def set_text(self, text: str) -> None:
        """Replace the document and scroll to the top."""
        self.text = text
        self.offset = 0
        self._width = -1

    def _layout(self, width: int) -> None:
        rows: list[tuple[str, str]] = []
        for raw in self.text.split("\n"):
            if raw.startswith("# "):
                if rows and rows[-1][1] != "":
                    rows.append(("", ""))
                rows.append((raw[2:], "h1"))
                rows.append(("─" * min(width, mlen(raw[2:]) + 2), "rule"))
            elif raw.startswith("## "):
                rows.append((raw[3:], "h2"))
            elif raw.startswith("- ") or raw.startswith("* "):
                body = wrap_plain(mstrip(raw[2:]), max(1, width - 4)) if mlen(raw) > width - 2 else [raw[2:]]
                rows.append(("  • " + body[0], "bullet"))
                rows.extend(("    " + b, "bullet") for b in body[1:])
            else:
                if mlen(raw) <= width:
                    rows.append((raw, ""))
                else:
                    rows.extend((r, "") for r in wrap_plain(mstrip(raw), width))
        self._rows = rows
        self._width = width

    def handle(self, ev) -> bool:
        page = max(1, self._height - 1)
        if isinstance(ev, Mouse):
            if self._local_mouse(ev) is None:
                return False
            if ev.action == "scroll_up":
                self.offset -= 3
            elif ev.action == "scroll_down":
                self.offset += 3
            else:
                return False
        elif isinstance(ev, Key):
            if getattr(self, "_group", None) is not None and not self.focused:
                return False
            if ev in UP_KEYS:
                self.offset -= 1
            elif ev in DOWN_KEYS:
                self.offset += 1
            elif ev in ("pageup", "b", "shift+space"):
                self.offset -= page
            elif ev in ("pagedown", "space", "f"):
                self.offset += page
            elif ev in ("home", "g"):
                self.offset = 0
            elif ev in ("end", "G"):
                self.offset = 10 ** 9
            else:
                return False
        else:
            return False
        self.offset = max(0, min(self.offset, max(0, len(self._rows) - self._height)))
        return True

    @property
    def at_end(self) -> bool:
        """True when the last line is visible."""
        return self.offset >= len(self._rows) - self._height

    def draw(self, s: Surface) -> None:
        super().draw(s)
        width = s.width - 1
        if width != self._width:
            self._layout(width)
        self._height = s.height
        self.offset = max(0, min(self.offset, max(0, len(self._rows) - s.height)))
        for row in range(s.height):
            n = self.offset + row
            if n >= len(self._rows):
                break
            text, kind = self._rows[n]
            st = {"h1": T().title, "h2": T().accent, "rule": T().border, "bullet": T().text}.get(kind, T().text)
            s.markup(0, row, text, st)
        scrollbar(s, s.width - 1, 0, s.height, self.offset, s.height, len(self._rows))


# ----------------------------------------------------------------- text input
class TextInput(Widget):
    """Single-line editor: cursor movement, word delete, history, paste.

    Selecting: drag with the mouse, double-click a word, triple-click for everything,
    shift+click, or shift with ←→, home/end and ctrl+←→. Typing, pasting, backspace and delete
    act on the selection; :meth:`cut` and :meth:`copy` give its text (nothing when masked).
    Ctrl+L selects everything."""

    can_focus = True
    DOUBLE_CLICK = 0.4
    _clock = staticmethod(time.monotonic)   # swapped in tests

    def __init__(self, value: str = "", placeholder: str = "", on_submit: Callable | None = None,
                 max_length: int | None = None, mask: str | None = None,
                 validate: Callable[[str], None] | None = None, on_change: Callable | None = None):
        super().__init__()
        if max_length is not None and max_length < 0:
            from ...errors import HearthValueError
            raise HearthValueError(f"max_length can't be negative ({max_length})")
        self.value = str(value)
        self.cursor = len(self.value)
        self.placeholder = placeholder
        self.on_submit = on_submit
        self.on_change = on_change
        self.max_length = max_length
        self.mask = mask            # e.g. "•" for passwords
        self.validator = validate   # raises ValidationError when the value is bad
        self.error: str | None = None
        self.history: list[str] = []
        self._hist_i = 0
        self.anchor: int | None = None
        """Where the selection started (the cursor is its other end), or None."""
        self._dragging = False
        self._clicks = (-1.0, -1, -1, 0)

    def validate(self) -> None:
        """Run the validator; stores and re-raises a ValidationError."""
        from ...errors import ValidationError, translate
        self.error = None
        if self.validator is None:
            return
        try:
            self.validator(self.value)
        except ValidationError as e:
            self.error = e.message
            raise
        except Exception as e:  # noqa: BLE001 - user validators may raise anything
            err = translate(e)
            self.error = err.message
            raise ValidationError(err.message, cause=e, value=self.value) from e

    # ----------------------------------------------------------- selection
    @property
    def selection(self) -> tuple[int, int] | None:
        """The selected stretch as ``(start, end)`` indexes, or None."""
        if self.anchor is None:
            return None
        a = max(0, min(self.anchor, len(self.value)))
        if a == self.cursor:
            return None
        return (a, self.cursor) if a < self.cursor else (self.cursor, a)

    @property
    def selected_text(self) -> str:
        """The selected text ("" when nothing is selected)."""
        sel = self.selection
        return self.value[sel[0]:sel[1]] if sel else ""

    def select(self, start: int, end: int) -> None:
        """Select from ``start`` to ``end``; the cursor goes to ``end``."""
        n = len(self.value)
        self.anchor = max(0, min(int(start), n))
        self.cursor = max(0, min(int(end), n))

    def select_all(self) -> None:
        """Select the whole value."""
        self.select(0, len(self.value))

    def clear_selection(self) -> None:
        """Select nothing."""
        self.anchor = None

    def _remove_selection(self) -> str:
        sel = self.selection
        self.anchor = None
        if sel is None:
            return ""
        text = self.value[sel[0]:sel[1]]
        self.value = self.value[:sel[0]] + self.value[sel[1]:]
        self.cursor = sel[0]
        return text

    def cut(self) -> str:
        """Delete the selection and give its text ("" when masked or nothing is selected)."""
        if self.mask or self.selection is None:
            return ""
        before = self.value
        text = self._remove_selection()
        self.error = None
        if self.on_change and self.value != before:
            self.on_change(self.value)
        return text

    def copy(self) -> str:
        """The selection's text ("" when masked or nothing is selected)."""
        return "" if self.mask else self.selected_text

    def _at(self, x: int) -> int:
        """The index under display column ``x`` (scroll included)."""
        shown = self.mask * len(self.value) if self.mask else self.value
        acc = i = 0
        for ch in graphemes(shown):
            cw = display_width(ch)
            if acc + cw > x:
                return i
            acc += cw
            i += len(ch)
        return i

    def _mouse(self, ev: Mouse) -> bool:
        s = self._surface
        if self._dragging and ev.action in ("drag", "move", "release") and s is not None:
            if ev.action == "release":
                self._dragging = False
                if self.selection is None:
                    self.anchor = None
            else:
                self.cursor = self._at(max(0, s.to_local(ev.x, ev.y)[0] + getattr(self, "_scroll", 0)))
            return True
        pos = self._local_mouse(ev)
        if pos is None or ev.action != "press":
            return False
        at = self._at(max(0, pos[0] + getattr(self, "_scroll", 0)))
        if ev.button != "left":
            sel = self.selection
            if sel is None or not sel[0] <= at <= sel[1]:
                self.anchor, self.cursor = None, at
            return True
        now = self._clock()
        t, x, y, n = self._clicks
        n = n + 1 if now - t <= self.DOUBLE_CLICK and (x, y) == (ev.x, ev.y) else 1
        self._clicks = (now, ev.x, ev.y, n)
        if n == 1 and ev.mods & SHIFT:
            if self.anchor is None:
                self.anchor = self.cursor
            self.cursor = at
            self._dragging = True
        elif n == 2:
            from .textarea import word_span
            if self.mask:
                self.select_all()
            else:
                self.select(*word_span(self.value, at))
        elif n >= 3:
            self.select_all()
        else:
            self.cursor = self.anchor = at
            self._dragging = True
        return True

    def drop_accepts(self, data) -> bool:
        """Takes dragged text (see ``hearthglyph.term.dragdrop``)."""
        return isinstance(data.value, str) and data.kind in ("text", "item")

    def drop(self, data, x: int, y: int) -> bool:
        """Put dragged text where it was let go (newlines become spaces)."""
        s = self._surface
        if s is None or not self.drop_accepts(data):
            return False
        before = self.value
        self.anchor = None
        self.cursor = self._at(max(0, s.to_local(x, y)[0] + getattr(self, "_scroll", 0)))
        self._insert(str(data.value))
        if self.value != before:
            self.error = None
            if self.on_change:
                self.on_change(self.value)
        return True

    def _insert(self, text: str) -> None:
        self._remove_selection()
        text = text.replace("\n", " ")
        if self.max_length is not None:
            text = text[: max(0, self.max_length - len(self.value))]
        self.value = self.value[:self.cursor] + text + self.value[self.cursor:]
        self.cursor += len(text)

    def handle(self, ev) -> bool:
        before = self.value
        handled = self._handle(ev)
        if self.value != before:
            self.error = None
            if self.on_change:
                self.on_change(self.value)
        return handled

    _MOVES = {"left": "left", "right": "right", "home": "home", "end": "end",
              "ctrl+left": "ctrl+left", "ctrl+right": "ctrl+right"}

    def _handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if isinstance(ev, Paste):
            self._insert(ev.text)
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        sel = self.selection
        if "shift+" in k and k.replace("shift+", "") in self._MOVES:    # stretch the selection
            if self.anchor is None:
                self.anchor = self.cursor
            self.anchor, keep = None, self.anchor
            self._handle(Key.parse(k.replace("shift+", "")))
            self.anchor = keep
            return True
        if k in ("left", "right") and sel is not None:                # land at its edge
            self.cursor = sel[0] if k == "left" else sel[1]
            self.anchor = None
            return True
        if k == "ctrl+l":
            self.select_all()
            return True
        if k == "escape" and sel is not None:
            self.anchor = None
            return True
        if k in ("backspace", "delete", "ctrl+d") and sel is not None:
            self._remove_selection()
            return True
        if not (ev.text and ev.text not in "\n\t") and k != "enter":
            self.anchor = None                            # any other key drops the selection
        v, c = self.value, self.cursor
        if ev == "enter":
            if self.on_submit:
                if v:
                    self.history.append(v)
                self._hist_i = len(self.history)
                self.on_submit(v)
        elif ev == "backspace":
            if c:
                self.value, self.cursor = v[:c - 1] + v[c:], c - 1
        elif ev in ("delete", "ctrl+d"):
            self.value = v[:c] + v[c + 1:]
        elif ev in ("left", "ctrl+b"):
            self.cursor = max(0, c - 1)
        elif ev in ("right", "ctrl+f"):
            self.cursor = min(len(v), c + 1)
        elif ev in ("home", "ctrl+a"):
            self.cursor = 0
        elif ev in ("end", "ctrl+e"):
            self.cursor = len(v)
        elif ev == "ctrl+u":
            self.value, self.cursor = v[c:], 0
        elif ev == "ctrl+k":
            self.value = v[:c]
        elif ev in ("ctrl+w", "alt+backspace"):
            i = c
            while i and v[i - 1] == " ":
                i -= 1
            while i and v[i - 1] != " ":
                i -= 1
            self.value, self.cursor = v[:i] + v[c:], i
        elif ev in ("ctrl+left", "alt+b"):
            i = c
            while i and v[i - 1] == " ":
                i -= 1
            while i and v[i - 1] != " ":
                i -= 1
            self.cursor = i
        elif ev in ("ctrl+right", "alt+f"):
            i = c
            while i < len(v) and v[i] == " ":
                i += 1
            while i < len(v) and v[i] != " ":
                i += 1
            self.cursor = i
        elif ev == "up" and self.history:
            self._hist_i = max(0, self._hist_i - 1)
            self.value = self.history[self._hist_i]
            self.cursor = len(self.value)
        elif ev == "down" and self.history:
            self._hist_i = min(len(self.history), self._hist_i + 1)
            self.value = self.history[self._hist_i] if self._hist_i < len(self.history) else ""
            self.cursor = len(self.value)
        elif ev.text and ev.text not in "\n\t":
            self._insert(ev.text)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        super().draw(s)
        w = s.width
        shown = self.mask * len(self.value) if self.mask else self.value
        before = display_width(shown[:self.cursor])
        scroll = max(0, before - w + 1)
        self._scroll = scroll
        st = T().bad if self.error else T().text
        if not self.value:
            s.text(0, 0, truncate(self.placeholder, w), T().muted)
            if self.focused or not hasattr(self, "_group"):
                s.set_cursor(0, 0)
            return
        x = -scroll
        sel = self.selection
        i = 0
        for ch in graphemes(shown):
            cw = display_width(ch)
            if x >= 0:
                s.text(x, 0, ch, T().selection if sel and sel[0] <= i < sel[1] else st)
            x += cw
            i += len(ch)
        if self.focused or not hasattr(self, "_group"):
            s.set_cursor(before - scroll, 0)


# --------------------------------------------------------------- helpers
def panel(s: Surface, rect: Rect | None = None, title: str | None = None, focus: bool = False,
          footer: str | None = None, border: str = "rounded", glass: float | None = None) -> Surface:
    """Filled, bordered panel; returns the inner surface.

    :param glass: instead of a solid fill, lay the panel's colour over what's already drawn this
        share of the way (0.8: a picture beneath shows faintly through). Only pictures do: letters
        and symbols beneath are wiped, so they can't mix with the panel's own text
    """
    th = T()
    fill = th.panel
    if glass is not None:
        from ..post import Fade, apply
        r = rect or s.bounds
        bg = th.panel.bg.rgb() if th.panel.bg is not None else (0, 0, 0)
        apply(s.sub(r), [Fade(max(0.0, min(1.0, glass)), "#%02x%02x%02x" % tuple(bg))])
        _wipe_text(s, r, th.panel)
        fill = None
    inner = s.box(rect, border=border, style=th.border_focus if focus else th.border,
                  title=title, title_style=th.title, fill=fill, footer=footer)
    return s.sub(inner)


def _picture(ch: str) -> bool:
    """A block or pixel character (half blocks, quadrants, sextants, octants, braille)."""
    o = ord(ch[0]) if ch else 0
    return (0x2580 <= o <= 0x259F or 0x2800 <= o <= 0x28FF or 0x1FB00 <= o <= 0x1FBFF
            or 0x1CC00 <= o <= 0x1CEBF)


def _wipe_text(s: Surface, rect: Rect, panel_style: Style) -> None:
    """Blank every cell in ``rect`` that holds anything but a picture (keeping its background and
    taking the panel's text colour, so text drawn later without one of its own looks even), and
    any wide character cut in half by its edges."""
    from ..buffer import CONT
    buf, W = s.buffer, s.buffer.width
    r = rect.move(s.rect.x, s.rect.y).intersect(s.clip)
    if r.w <= 0 or r.h <= 0:
        return
    for y in range(r.y, r.bottom):
        row = y * W
        if buf.chars[row + r.x] == CONT and r.x > 0:          # the left half sits outside
            buf.chars[row + r.x - 1] = " "
        for x in range(r.x, r.right):
            i = row + x
            if not _picture(buf.chars[i]):
                buf.chars[i] = " "
                buf.styles[i] = Style(panel_style.fg, buf.styles[i].bg)
        if r.right < W and buf.chars[row + r.right] == CONT:   # the right half sits outside
            buf.chars[row + r.right] = " "


def key_hints(s: Surface, y: int, hints: Iterable[tuple[str, str]], x: int = 0) -> int:
    """Draw ``[key] action`` hint chips on one row."""
    for key, action in hints:
        x = s.text(x, y, f" {key} ", T().highlight_dim)
        x = s.text(x, y, f" {translated(action)}  ", T().muted)
    return x


@dataclass
class Toast:
    text: str
    ttl: float = 2.5
    style: str = "info"
    age: float = field(default=0.0)


def _ui_sound(name: str) -> None:
    """The menus' little sounds, when a game has turned them on (see ``sound.set_ui_sounds``)."""
    from ..sound import ui_sound
    ui_sound(name)
