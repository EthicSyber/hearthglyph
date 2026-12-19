"""Windows inside an app: drag them by the title, resize them by the corner, stack, focus,
minimise, maximise and close them, and tile or cascade the lot::

    from hearthglyph.term.windows import Desktop, Window

    self.desk = Desktop()
    self.desk.add(Window("Notes", TextArea(text), x=2, y=1, w=40, h=12))
    self.desk.add(Window("Log", LogView(), x=20, y=6, w=50, h=10))

    def handle(self, ev):
        return self.desk.handle(ev)                 # clicks, drags, and keys for the top window

    def draw(self, s):
        self.desk.draw(s.sub(0, 2, s.width, s.height - 3))

A window's content is anything with ``draw(surface)``, and ``handle(ev)`` if it takes input
(every widget does). The window on top has the focus: keys go to it, and its frame is lit.
Each title bar has ``─`` (minimise), ``□`` (maximise, again to restore) and ``×`` (close);
minimised windows wait on a taskbar along the bottom, a click brings them back. For the
keyboard, :meth:`Desktop.next`, :meth:`~Desktop.move_mode` (arrows move, shift+arrows
resize, enter or esc when done) and the rest are there to bind to actions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import HearthValueError
from .buffer import Surface
from .keys import Key, Mouse
from .layout import Rect
from .width import truncate


@dataclass(eq=False)
class Window:
    """A window: a ``title`` (or a function giving it), its ``content``, where it is and how big
    (the frame included), and the smallest it may be.

    :param closable: has a × button (and :meth:`Desktop.close` works on it)
    :param resizable: can be resized (a grip in its corner) and maximised
    :param on_close: called when it closes; return False to keep it open (unsaved work)
    :param data: anything the app wants to keep with it
    """
    title: Any
    content: Any = None
    x: int = 2
    y: int = 1
    w: int = 40
    h: int = 12
    min_w: int = 16
    min_h: int = 5
    closable: bool = True
    resizable: bool = True
    on_close: Callable[["Window"], Any] | None = None
    data: dict = field(default_factory=dict)
    minimised: bool = False
    maximised: bool = False
    restore: tuple[int, int, int, int] | None = None

    @property
    def label(self) -> str:
        """The title as it shows now."""
        t = self.title
        try:
            return str(t() if callable(t) else t)
        except Exception:                               # noqa: BLE001 - a broken title shows blank
            return ""

    @property
    def rect(self) -> Rect:
        """Where it is on the desktop, frame included."""
        return Rect(self.x, self.y, self.w, self.h)


class Desktop:
    """A window manager: windows stacked bottom to top, the top one focused.

    :param taskbar: keep a row at the bottom for minimised windows (shown when there are some)
    """

    BUTTONS = "─□×"

    def __init__(self, taskbar: bool = True):
        self.windows: list[Window] = []                  # bottom to top
        self.taskbar = taskbar
        self.area = Rect(0, 0, 80, 24)                   # where the desktop was last drawn
        self._drag: tuple[str, Window, int, int, Rect] | None = None
        self._grab: Window | None = None
        self._chips: list[tuple[int, int, Window]] = []
        self.moving: Window | None = None                # the window in keyboard move mode
        self.on_focus: Callable[[Window | None], Any] | None = None

    # -------------------------------------------------------------- the stack
    @property
    def focused(self) -> Window | None:
        """The window on top that isn't minimised."""
        for win in reversed(self.windows):
            if not win.minimised:
                return win
        return None

    def add(self, win: Window, focus: bool = True) -> Window:
        """Put a window on the desktop (on top, focused, unless ``focus`` is False)."""
        if win.w < win.min_w or win.h < win.min_h:
            win.w, win.h = max(win.w, win.min_w), max(win.h, win.min_h)
        if win in self.windows:
            raise HearthValueError("that window is already on the desktop", value=win.label)
        if focus:
            self.windows.append(win)
        else:
            self.windows.insert(0, win)
        self._focus_changed()
        return win

    def focus(self, win: Window) -> None:
        """Bring a window to the top (and back from minimised)."""
        if win not in self.windows:
            raise HearthValueError("that window isn't on this desktop", value=win.label)
        win.minimised = False
        self.windows.remove(win)
        self.windows.append(win)
        self._focus_changed()

    def _focus_changed(self) -> None:
        top = self.focused
        for win in self.windows:                          # only the top window's widget has the keys
            if hasattr(win.content, "focused"):
                win.content.focused = win is top
        if self.on_focus:
            self.on_focus(top)

    def next(self, back: bool = False) -> Window | None:
        """Focus the next window (the one under the top, or the bottom one with ``back``)."""
        shown = [w for w in self.windows if not w.minimised]
        if len(shown) < 2:
            return self.focused
        if back:
            self.focus(shown[0])
        else:
            top = shown[-1]
            self.windows.remove(top)                      # the top goes to the bottom
            self.windows.insert(0, top)
            self._focus_changed()
        return self.focused

    def close(self, win: Window | None = None) -> bool:
        """Close a window (the focused one by default) unless its ``on_close`` says no."""
        win = win or self.focused
        if win is None or not win.closable:
            return False
        if win.on_close is not None and win.on_close(win) is False:
            return False
        self.windows.remove(win)
        if self.moving is win:
            self.moving = None
        self._focus_changed()
        return True

    def minimise(self, win: Window | None = None) -> None:
        """Send a window (the focused one by default) to the taskbar."""
        win = win or self.focused
        if win is not None:
            win.minimised = True
            self._focus_changed()

    def maximise(self, win: Window | None = None) -> None:
        """Fill the desktop with a window, or put it back if it already does."""
        win = win or self.focused
        if win is None or not win.resizable:
            return
        if win.maximised:
            win.maximised = False
            if win.restore:
                win.x, win.y, win.w, win.h = win.restore
        else:
            win.restore = (win.x, win.y, win.w, win.h)
            win.maximised = True
            a = self._room()
            win.x, win.y, win.w, win.h = 0, 0, a.w, a.h
        self.focus(win)

    def tile(self) -> None:
        """Lay the open windows side by side in a grid filling the desktop."""
        shown = [w for w in self.windows if not w.minimised]
        if not shown:
            return
        a = self._room()
        cols = 1
        while cols * cols < len(shown):
            cols += 1
        rows = -(-len(shown) // cols)
        for n, win in enumerate(shown):
            r, c = divmod(n, cols)
            x0, x1 = a.w * c // cols, a.w * (c + 1) // cols
            y0, y1 = a.h * r // rows, a.h * (r + 1) // rows
            win.maximised = False
            win.x, win.y, win.w, win.h = x0, y0, max(win.min_w, x1 - x0), max(win.min_h, y1 - y0)
        self._keep_all()

    def cascade(self) -> None:
        """Stack the open windows down and to the right of each other."""
        a = self._room()
        shown = [w for w in self.windows if not w.minimised]
        w = max(16, a.w * 2 // 3)
        h = max(5, a.h * 2 // 3)
        for n, win in enumerate(shown):
            win.maximised = False
            win.w, win.h = max(win.min_w, w), max(win.min_h, h)
            win.x, win.y = (n * 3) % max(1, a.w - w + 1), (n * 2) % max(1, a.h - h + 1)
        self._keep_all()

    def move_mode(self, win: Window | None = None) -> None:
        """Move and resize a window (the focused one) with the keys: arrows move it,
        shift+arrows resize it, enter or esc when done."""
        self.moving = win or self.focused

    # -------------------------------------------------------------- geometry
    def _room(self) -> Rect:
        a = self.area
        bar = 1 if self.taskbar and any(w.minimised for w in self.windows) else 0
        return Rect(0, 0, a.w, max(1, a.h - bar))

    def _keep(self, win: Window) -> None:
        a = self._room()
        win.w = max(win.min_w, min(win.w, a.w))
        win.h = max(win.min_h, min(win.h, a.h))
        win.x = max(0, min(win.x, a.w - min(win.w, a.w)))
        win.y = max(0, min(win.y, a.h - min(win.h, a.h)))

    def _keep_all(self) -> None:
        for win in self.windows:
            self._keep(win)

    def window_at(self, x: int, y: int) -> Window | None:
        """The window on top at screen cell ``(x, y)``, if any."""
        lx, ly = x - self.area.x, y - self.area.y
        for win in reversed(self.windows):
            if not win.minimised and win.x <= lx < win.x + win.w and win.y <= ly < win.y + win.h:
                return win
        return None

    def _part(self, win: Window, x: int, y: int) -> str:
        """What of the window is at screen cell (x, y): a button, the title, the grip or the inside."""
        lx, ly = x - self.area.x - win.x, y - self.area.y - win.y
        if ly == 0:
            buttons = self._buttons(win)
            right = win.w - 2
            for name in reversed(buttons):
                if right - 2 <= lx <= right:
                    return name
                right -= 3
            return "title"
        if win.resizable and not win.maximised and lx >= win.w - 2 and ly == win.h - 1:
            return "grip"
        return "inside"

    @staticmethod
    def _buttons(win: Window) -> list[str]:
        out = ["minimise"]
        if win.resizable:
            out.append("maximise")
        if win.closable:
            out.append("close")
        return out

    # -------------------------------------------------------------- input
    def handle(self, ev: Any) -> bool:
        """Clicks, drags and the taskbar; keys for the focused window (or for moving it)."""
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if isinstance(ev, Key) and self.moving is not None:
            return self._move_key(str(ev))
        top = self.focused
        if top is not None and hasattr(top.content, "handle"):
            return bool(top.content.handle(ev))
        return False

    def let_go(self) -> None:
        """Forget a drag in progress (for a scene whose drag-and-drop took the release)."""
        self._grab = None
        self._drag = None

    def _move_key(self, k: str) -> bool:
        win = self.moving
        steps = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
        if k in ("enter", "escape"):
            self.moving = None
        elif k in steps:
            dx, dy = steps[k]
            win.x, win.y = win.x + dx * 2, win.y + dy
            win.maximised = False
        elif k.startswith("shift+") and k[6:] in steps and win.resizable:
            dx, dy = steps[k[6:]]
            win.w, win.h = win.w + dx * 2, win.h + dy
            win.maximised = False
        else:
            return True                                   # other keys wait until it's done
        self._keep(win)
        return True

    def _mouse(self, ev: Mouse) -> bool:
        if self._drag is not None:
            kind, win, sx, sy, start = self._drag
            if ev.action == "release":
                self._drag = None
                return True
            if ev.action in ("drag", "move"):
                dx, dy = ev.x - sx, ev.y - sy
                if kind == "move":
                    win.x, win.y = start.x + dx, start.y + dy
                else:
                    win.w, win.h = start.w + dx, start.h + dy
                win.maximised = False
                self._keep(win)
                return True
        grab = self._grab
        if grab is not None and ev.action in ("drag", "move", "release"):
            if ev.action == "release":                   # a drag that began in a window's content
                self._grab = None                        # stays with it, even outside the window
            if grab in self.windows and hasattr(grab.content, "handle"):
                grab.content.handle(ev)
            return True
        if ev.action == "press" and ev.button == "left":
            for a, b, win in self._chips:                   # the taskbar
                if ev.y == self.area.y + self.area.h - 1 and a <= ev.x < b:
                    self.focus(win)
                    return True
        win = self.window_at(ev.x, ev.y)
        if win is None:
            return False
        if ev.action == "press" and ev.button == "left":
            if win is not self.focused:
                self.focus(win)
            part = self._part(win, ev.x, ev.y)
            if part == "close":
                self.close(win)
                return True
            if part == "minimise":
                self.minimise(win)
                return True
            if part == "maximise":
                self.maximise(win)
                return True
            if part in ("title", "grip"):
                self._drag = ("move" if part == "title" else "size", win, ev.x, ev.y, win.rect)
                return True
        if ev.action == "press" and win is not self.focused:
            self.focus(win)
        if hasattr(win.content, "handle"):
            win.content.handle(ev)
            if ev.action == "press" and ev.button == "left":
                self._grab = win
        return True                                        # a window takes what falls on it

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        """Draw the windows (bottom first) and the taskbar."""
        from .theme import current
        th = current()
        self.area = Rect(s.rect.x, s.rect.y, s.width, s.height)
        self._keep_all()
        top = self.focused
        for win in self.windows:
            if win.minimised:
                continue
            on = win is top
            r = win.rect
            frame = s.sub(r.x, r.y, r.w, r.h)
            frame.box(None, border="double" if (on and self.moving is win) else "rounded",
                      style=th.border_focus if on else th.border, fill=th.panel)
            bar_style = th.highlight if on else th.highlight_dim
            frame.text(1, 0, " " * max(0, r.w - 2), bar_style)
            buttons = self._buttons(win)
            title_room = max(0, r.w - 4 - 3 * len(buttons))
            frame.text(2, 0, truncate(win.label, title_room), bar_style)
            x = r.w - 1 - 3 * len(buttons)
            for name in buttons:
                glyph = {"minimise": "─", "maximise": "❐" if win.maximised else "□", "close": "×"}[name]
                frame.text(x, 0, f" {glyph} ", bar_style)
                x += 3
            inner = frame.sub(1, 1, max(0, r.w - 2), max(0, r.h - 2))
            if win.content is not None and hasattr(win.content, "draw"):
                win.content.draw(inner)
            if win.resizable and not win.maximised:
                frame.text(r.w - 1, r.h - 1, "◢", th.border_focus if on else th.border)
        self._chips = []
        mins = [w for w in self.windows if w.minimised]
        if self.taskbar and mins:
            y = s.height - 1
            s.text(0, y, " " * s.width, th.highlight_dim)
            x = 1
            for win in mins:
                chip = f" ▭ {truncate(win.label, 16)} "
                start = x
                x = s.text(x, y, chip, th.highlight_dim + "bold")
                self._chips.append((s.rect.x + start, s.rect.x + x, win))
                x += 1
                if x >= s.width:
                    break


__all__ = ["Desktop", "Window"]
