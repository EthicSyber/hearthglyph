"""Ready-made dialogs: a command palette and a file picker.

Both open over the current scene and close themselves::

    open_palette(app, [
        Command("Save", self.save, key="ctrl+s"),
        Command("Open file…", lambda: pick_file(app, on_pick=self.open), group="File"),
        Command("Theme: frost", lambda: set_theme("frost"), group="View"),
    ])

    pick_file(app, start="~/Documents", patterns=["*.md", "*.txt"], on_pick=self.open)
    pick_file(app, mode="save", name="notes.md", on_pick=self.save_as)
    pick_file(app, mode="folder", on_pick=self.use_folder)
"""
from __future__ import annotations

import fnmatch
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from ..errors import HearthTypeError, HearthValueError
from .app import App, Scene
from .buffer import Surface
from .fuzzy import fuzzy_filter, highlight_spans
from .keys import Key, Mouse, Paste
from .layout import Rect
from .theme import current as theme
from .widgets import TextInput, panel, scrollbar
from .width import display_width, truncate


# =================================================================== command palette
@dataclass
class Command:
    """Something the palette can run.

    :param label: what it's called (what people type to find it)
    :param action: called with no arguments when chosen
    :param hint: a short description shown beside it
    :param key: the shortcut, if it has one, shown for reference
    :param group: a category shown before the label ("File", "View")
    :param enabled: show it greyed out and don't run it when False
    :param icon: a character or two shown before it
    :param checked: True or False for something that's on or off (shown ✓, or ● and ○ with
        ``radio``); None for the rest
    """
    label: str
    action: Callable[[], object]
    hint: str = ""
    key: str = ""
    group: str = ""
    enabled: bool = True
    icon: str = ""
    checked: bool | None = None
    radio: bool = False

    @property
    def prefix(self) -> str:
        """The tick or dot and the icon shown before the title (empty for plain commands)."""
        mark = "" if self.checked is None else (("●" if self.checked else "○") if self.radio
                                                else ("✓" if self.checked else " "))
        parts = [p for p in (mark, self.icon) if p]
        return " ".join(parts) + " " if parts else ""

    @property
    def title(self) -> str:
        """``"Group: Label"`` (what's matched against)."""
        return f"{self.group}: {self.label}" if self.group else self.label


class CommandPalette(Scene):
    """Type to find a command; ↑↓ choose, enter runs it, esc closes.

    ``commands`` is a list, or a function returning one (called each time the palette opens, so
    it can depend on the app's state). Recently run commands are listed first while the search
    box is empty.
    """
    app_keys = False
    opaque = False

    def __init__(self, commands: "Sequence[Command] | Callable[[], Sequence[Command]]",
                 placeholder: str = "Type a command…", width: int = 64, max_rows: int = 12):
        if not callable(commands):
            commands = list(commands)
            for c in commands:
                if not isinstance(c, Command):
                    raise HearthTypeError(f"the palette takes Command objects, not {type(c).__name__}", value=c)
        self._source = commands
        self.commands: list[Command] = []
        self.placeholder, self.width, self.max_rows = placeholder, width, max_rows
        self.input = TextInput(placeholder=placeholder, on_change=lambda _v: self._filter())
        self.input.focused = True
        self.index = 0
        self.offset = 0
        self.results: list[tuple[Command, list[int]]] = []
        self._list_surface: Surface | None = None
        self._box: Surface | None = None

    def _recents(self) -> list[str]:
        """Titles of recently run commands, newest first (kept on the app)."""
        return self.app.__dict__.setdefault("_palette_recent", [])

    def on_enter(self) -> None:
        cmds = self._source() if callable(self._source) else self._source
        cmds = list(cmds)
        for c in cmds:
            if not isinstance(c, Command):
                raise HearthTypeError(f"the palette takes Command objects, not {type(c).__name__}", value=c)
        self.commands = cmds
        self._filter()

    def _filter(self) -> None:
        q = self.input.value
        if q.strip():
            self.results = [(c, pos) for c, _score, pos in fuzzy_filter(q, self.commands, key=lambda c: c.title)]
        else:
            recent = self._recents()
            order = {t: i for i, t in enumerate(recent)}
            ranked = sorted(enumerate(self.commands), key=lambda p: (order.get(p[1].title, len(order)), p[0]))
            self.results = [(c, []) for _, c in ranked]
        self.index = 0
        self.offset = 0
        self._skip(1)

    def _skip(self, step: int) -> None:
        n = len(self.results)
        for _ in range(n):
            if self.results[self.index][0].enabled:
                return
            self.index = (self.index + step) % n

    def _move(self, step: int) -> None:
        if not self.results:
            return
        self.index = (self.index + step) % len(self.results)
        self._skip(step)

    def run(self, cmd: Command) -> None:
        """Close the palette and run ``cmd``."""
        if not cmd.enabled:
            return
        recent = self._recents()
        if cmd.title in recent:
            recent.remove(cmd.title)
        recent.insert(0, cmd.title)
        del recent[20:]
        self.app.pop(self)
        cmd.action()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "ctrl+c"):
                self.app.pop(self)
            elif ev in ("up", "ctrl+p", "shift+tab"):
                self._move(-1)
            elif ev in ("down", "ctrl+n", "tab"):
                self._move(1)
            elif ev == "pageup":
                self._move(-self.max_rows)
            elif ev == "pagedown":
                self._move(self.max_rows)
            elif ev == "enter":
                if self.results:
                    self.run(self.results[self.index][0])
            else:
                self.input.handle(ev)
            return True
        if isinstance(ev, Paste):
            self.input.handle(ev)
            return True
        if isinstance(ev, Mouse) and self._list_surface is not None:
            s = self._list_surface
            if ev.action in ("scroll_up", "scroll_down"):
                self._move(-1 if ev.action == "scroll_up" else 1)
            elif s.hit(ev.x, ev.y) and ev.action in ("press", "move"):
                _, ly = s.to_local(ev.x, ev.y)
                i = self.offset + ly
                if 0 <= i < len(self.results) and self.results[i][0].enabled:
                    self.index = i
                    if ev.action == "press":
                        self.run(self.results[i][0])
            elif ev.action == "press" and not s.hit(ev.x, ev.y) and self._box and not self._box.hit(ev.x, ev.y):
                self.app.pop(self)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        s.recolor("dim")
        w = min(self.width, s.width - 2)
        rows = max(1, min(self.max_rows, len(self.results), s.height - 6))
        h = rows + 4
        r = Rect((s.width - w) // 2, max(0, min(3, s.height - h)), w, min(h, s.height))
        box = panel(s, r, None, focus=True, footer=f"{len(self.results)} of {len(self.commands)}")
        self._box = box
        box.text(0, 0, "› ", th.accent)
        self.input.draw(box.sub(2, 0, box.width - 2, 1))
        box.text(0, 1, "─" * box.width, th.border)
        lst = box.sub(0, 2, box.width, box.height - 2)
        self._list_surface = lst
        if not self.results:
            lst.text(1, 0, "No matching commands", th.muted)
            return
        if self.index < self.offset:
            self.offset = self.index
        elif self.index >= self.offset + lst.height:
            self.offset = self.index - lst.height + 1
        for row in range(lst.height):
            i = self.offset + row
            if i >= len(self.results):
                break
            cmd, pos = self.results[i]
            sel = i == self.index
            base = th.highlight if sel else (th.text if cmd.enabled else th.muted)
            lst.text(0, row, " " * (lst.width - 1), base)
            x = 1
            if cmd.prefix:
                x = lst.text(x, row, cmd.prefix, base if sel else (th.accent if cmd.enabled else th.muted))
            start = x
            for chunk, matched in highlight_spans(truncate(cmd.title, lst.width - 2 - x), pos):
                st = base + ("bold underline" if matched else "")
                if cmd.group and x - start < len(cmd.group) + 2 and not sel and not matched:
                    st = th.muted
                x = lst.text(x, row, chunk, st)
            right = " ".join(p for p in (cmd.hint, f"[{cmd.key}]" if cmd.key else "") if p)
            if right and x + 2 + display_width(right) < lst.width - 1:
                lst.text(lst.width - 2 - display_width(right), row, right, base if sel else th.muted)
        scrollbar(lst, lst.width - 1, 0, lst.height, self.offset, lst.height, len(self.results))


def open_palette(app: App, commands: "Sequence[Command] | Callable[[], Sequence[Command]]",
                 **kw) -> CommandPalette:
    """Open a :class:`CommandPalette` over the current scene."""
    p = CommandPalette(commands, **kw)
    app.push(p)
    return p


# ======================================================================== text prompt
class TextPrompt(Scene):
    """Ask for one line of text. enter submits, esc cancels.

    ``validate(text)`` may raise :class:`~hearthglyph.errors.ValidationError` (or any
    :class:`~hearthglyph.errors.HearthValueError`); its message is shown and the prompt stays open.
    """
    app_keys = False
    opaque = False

    def __init__(self, title: str, prompt: str = "", on_submit: Callable[[str], object] | None = None,
                 value: str = "", validate: Callable[[str], object] | None = None,
                 on_cancel: Callable[[], object] | None = None, width: int = 56, placeholder: str = ""):
        self.title, self.prompt, self.width = title, prompt, width
        self.on_submit, self.on_cancel, self.validate = on_submit, on_cancel, validate
        self.input = TextInput(value, placeholder=placeholder)
        self.input.focused = True
        self.error = ""

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "escape":
            self.app.pop(self)
            if self.on_cancel:
                self.on_cancel()
        elif isinstance(ev, Key) and ev == "enter":
            text = self.input.value
            if self.validate:
                try:
                    self.validate(text)
                except HearthValueError as e:
                    self.error = e.message
                    return True
            self.app.pop(self)
            if self.on_submit:
                self.on_submit(text)
        elif isinstance(ev, (Key, Paste)):
            self.error = ""
            self.input.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        s.recolor("dim")
        w = min(self.width, s.width - 2)
        r = Rect(0, 0, s.width, s.height).centered(w, 6 if self.error else 5)
        box = panel(s, r, self.title, focus=True, footer="enter ok · esc cancel")
        box.text(0, 0, truncate(self.prompt, box.width), th.text)
        box.fill(" ", th.highlight_dim, Rect(0, 1, box.width, 1))
        self.input.draw(box.sub(0, 1, box.width, 1))
        if self.error:
            box.text(0, 2, truncate("⚠ " + self.error, box.width), th.bad)


def ask_text(app: App, title: str, prompt: str = "", on_submit: Callable[[str], object] | None = None,
             **kw) -> TextPrompt:
    """Open a :class:`TextPrompt` over the current scene."""
    p = TextPrompt(title, prompt, on_submit, **kw)
    app.push(p)
    return p


# ======================================================================= file picker
@dataclass
class Entry:
    """One row in the file picker."""
    name: str
    path: Path
    is_dir: bool
    size: int = 0
    hidden: bool = False


def _human(n: int) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return str(n)


CHOOSE = "✓ choose this folder"


#: Check save names against the rules of Windows file systems (on Windows only).
WINDOWS_NAMES = os.name == "nt"
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def windows_name_problem(name: str) -> str | None:
    """Why Windows wouldn't accept ``name`` as a file name, or ``None`` if it would."""
    bad = sorted(set(name) & set('<>:"|?*\\'))
    if bad:
        return "File names can't contain " + " ".join(bad) + "."
    if name.endswith((".", " ")):
        return "File names can't end with a dot or a space."
    if name.split(".")[0].strip().upper() in _RESERVED:
        return f"{name.split('.')[0]} is a reserved name on Windows."
    return None


def short_path(path: Path, width: int) -> str:
    """``path`` for display in ``width`` columns: ``~`` for home, and long paths keep their end
    (``…/projects/notes``), since the folder you're in is the part that matters."""
    text = str(path)
    home = str(Path.home())
    if text == home or text.startswith(home + os.sep):
        text = "~" + text[len(home):]
    if width <= 0:
        return ""
    if display_width(text) <= width:
        return text
    if width == 1:
        return "…"
    out = ""
    for ch in reversed(text):
        if display_width(out) + display_width(ch) + 1 > width:
            break
        out = ch + out
    return "…" + out


class FilePicker(Scene):
    """Browse folders and pick a file (``mode="open"``), a name to save as (``"save"``) or a
    folder (``"folder"``).

    Type to filter the list. enter opens a folder or picks a file, backspace on an empty filter
    goes up a level, ``ctrl+h`` shows hidden files, tab moves to the name box when saving, and
    esc cancels. ``on_pick`` receives a :class:`pathlib.Path`; ``on_cancel`` is called if it's
    closed without one.

    :param patterns: only show files matching these globs (``["*.py", "*.md"]``)
    :param name: the starting file name when saving
    """
    app_keys = False
    opaque = False

    def __init__(self, start: "str | os.PathLike[str] | None" = None, mode: str = "open",
                 patterns: Iterable[str] = (), on_pick: Callable[[Path], object] | None = None,
                 on_cancel: Callable[[], object] | None = None, name: str = "", title: str | None = None,
                 show_hidden: bool = False, confirm_overwrite: bool = True):
        if mode not in ("open", "save", "folder"):
            raise HearthValueError(f"mode must be 'open', 'save' or 'folder', not {mode!r}", value=mode)
        self.mode = mode
        self.patterns = [p for p in patterns]
        self.on_pick, self.on_cancel = on_pick, on_cancel
        self.title = title or {"open": "Open file", "save": "Save as", "folder": "Choose folder"}[mode]
        self.show_hidden = show_hidden
        self.confirm_overwrite = confirm_overwrite
        self.filter = TextInput(placeholder="type to filter", on_change=lambda _v: self._apply())
        self.name = TextInput(name, placeholder="file name", on_submit=lambda _v: self._save())
        self.focus = "filter"
        self.filter.focused = True
        self.index = self.offset = 0
        self.error = ""
        self.entries: list[Entry] = []
        self.view: list[tuple[Entry, list[int]]] = []
        self._list_surface: Surface | None = None
        p = Path(start).expanduser() if start else Path.cwd()
        if p.is_file():
            if mode == "save" and not name:
                self.name.value = p.name
                self.name.cursor = len(p.name)
            p = p.parent
        self.go(p if p.is_dir() else Path.cwd())

    # ------------------------------------------------------------ folders
    def go(self, folder: Path, select: str | None = None) -> None:
        """Show ``folder`` (errors such as permission denied are shown, not raised)."""
        try:
            folder = folder.resolve()
            with os.scandir(folder) as it:
                raw = list(it)
        except OSError as e:
            self.error = f"{e.strerror or e}: {folder.name or folder}"
            return
        self.cwd = folder
        self.error = ""
        entries = []
        for d in raw:
            try:
                is_dir = d.is_dir()
                size = 0 if is_dir else d.stat().st_size
                hidden = d.name.startswith(".") or bool(getattr(d.stat(), "st_file_attributes", 0)
                                                        & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))
            except OSError:
                continue                         # broken links and the like
            if not is_dir and self.mode == "folder":
                continue
            if not is_dir and self.patterns and not any(fnmatch.fnmatch(d.name.lower(), p.lower())
                                                        for p in self.patterns):
                continue
            entries.append(Entry(d.name, Path(d.path), is_dir, size, hidden))
        entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        self.entries = entries
        self.filter.value, self.filter.cursor = "", 0
        self._apply()
        if select:
            for i, (e, _) in enumerate(self.view):
                if e.name == select:
                    self.index = i
                    break

    def _apply(self) -> None:
        shown = [e for e in self.entries if self.show_hidden or not e.hidden]
        up = [] if self.cwd.parent == self.cwd else [Entry("..", self.cwd.parent, True)]
        if self.mode == "folder":
            up = [Entry(CHOOSE, self.cwd, True)] + up
        q = self.filter.value
        if q.strip():
            self.view = [(e, pos) for e, _s, pos in fuzzy_filter(q, shown, key=lambda e: e.name)]
        else:
            self.view = [(e, []) for e in up + shown]
        self.index = self.offset = 0

    def up(self) -> None:
        """Go to the parent folder, keeping the folder we came from highlighted."""
        if self.cwd.parent != self.cwd:
            self.go(self.cwd.parent, select=self.cwd.name)

    # ------------------------------------------------------------- choose
    def _finish(self, path: Path) -> None:
        self.app.pop(self)
        if self.on_pick:
            self.on_pick(path)

    def _activate(self) -> None:
        if not self.view:
            return
        e = self.view[self.index][0]
        if e.name == CHOOSE:
            self._finish(self.cwd)
        elif e.is_dir:
            if e.name == "..":
                self.up()
            else:
                self.go(e.path)
        elif self.mode == "open":
            self._finish(e.path)
        elif self.mode == "save":
            self.name.value, self.name.cursor = e.name, len(e.name)
            self.focus = "name"

    def _save(self) -> None:
        name = self.name.value.strip()
        if not name or name in (".", "..") or "/" in name or (os.sep != "/" and os.sep in name):
            self.error = "Enter a file name (no slashes)."
            return
        if any(ord(ch) < 32 for ch in name):
            self.error = "File names can't contain line breaks or control characters."
            return
        if len(name.encode("utf-8", "surrogatepass")) > 255:
            self.error = "That name is too long (the most is 255 bytes)."
            return
        if WINDOWS_NAMES:
            problem = windows_name_problem(name)
            if problem:
                self.error = problem
                return
        path = self.cwd / name
        try:
            is_dir, exists = path.is_dir(), path.exists()
        except OSError as e:
            self.error = f"{e.strerror or e}"
            return
        if is_dir:
            self.go(path)
            return
        if exists and self.confirm_overwrite:
            from .app import confirm
            confirm(self.app, "Replace", f"{name} already exists. Replace it?", lambda: self._finish(path))
            return
        self._finish(path)

    def cancel(self) -> None:
        """Close without picking."""
        self.app.pop(self)
        if self.on_cancel:
            self.on_cancel()

    # -------------------------------------------------------------- input
    def _move(self, step: int) -> None:
        if self.view:
            self.index = max(0, min(len(self.view) - 1, self.index + step))

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev == "escape":
                self.cancel()
            elif ev == "tab" and self.mode == "save":
                self.focus = "name" if self.focus == "filter" else "filter"
            elif ev == "ctrl+h":
                self.show_hidden = not self.show_hidden
                self._apply()
            elif self.focus == "name":
                if ev == "enter":
                    self._save()
                elif ev in ("up", "down"):
                    self.focus = "filter"
                else:
                    self.name.handle(ev)
            elif ev == "up":
                self._move(-1)
            elif ev == "down":
                self._move(1)
            elif ev == "pageup":
                self._move(-10)
            elif ev == "pagedown":
                self._move(10)
            elif ev == "home" and not self.filter.value:
                self.index = 0
            elif ev == "end" and not self.filter.value:
                self.index = max(0, len(self.view) - 1)
            elif ev == "enter":
                self._activate()
            elif ev == "ctrl+s" and self.mode == "folder":
                self._finish(self.cwd)
            elif ev in ("backspace", "left") and not self.filter.value:
                self.up()
            elif ev == "right" and not self.filter.value and self.view and self.view[self.index][0].is_dir:
                self._activate()
            elif ev == "~" and not self.filter.value:
                self.go(Path.home())
            else:
                self.filter.handle(ev)
            return True
        if isinstance(ev, Paste):
            text = ev.text.strip()
            p = Path(text).expanduser()
            if text and p.is_dir():
                self.go(p)
            elif text and p.is_file() and self.mode == "open":
                self._finish(p)
            else:
                (self.name if self.focus == "name" else self.filter).handle(ev)
            return True
        if isinstance(ev, Mouse) and self._list_surface is not None:
            s = self._list_surface
            if ev.action in ("scroll_up", "scroll_down"):
                self.offset = max(0, self.offset + (-3 if ev.action == "scroll_up" else 3))
            elif ev.action == "press" and s.hit(ev.x, ev.y):
                _, ly = s.to_local(ev.x, ev.y)
                i = self.offset + ly
                if 0 <= i < len(self.view):
                    if i == self.index:
                        self._activate()
                    self.index = i
        return True

    def draw(self, s: Surface) -> None:
        th = theme()
        s.recolor("dim")
        w = min(80, s.width - 2)
        h = min(s.height - 2, 26)
        r = Rect(0, 0, s.width, s.height).centered(w, h)
        foot = {"open": "enter open · ⌫ up · ctrl+h hidden · esc cancel",
                "save": "tab name · enter save · ⌫ up · esc cancel",
                "folder": "enter open · ctrl+s choose · ⌫ up · esc cancel"}[self.mode]
        box = panel(s, r, self.title, focus=True, footer=foot)
        pats = " ".join(self.patterns)
        if display_width(pats) > box.width // 2:
            pats = truncate(pats, box.width // 2)
        room = box.width - (display_width(pats) + 2 if pats else 0)
        box.text(0, 0, short_path(self.cwd, room), th.title)
        if pats:
            box.text(box.width - display_width(pats), 0, pats, th.muted)
        box.text(0, 1, "/ ", th.accent if self.focus == "filter" else th.muted)
        self.filter.focused = self.focus == "filter"
        self.filter.draw(box.sub(2, 1, box.width - 2, 1))
        bottom = 2 if self.mode == "save" else 1
        lst = box.sub(0, 2, box.width, max(1, box.height - 2 - bottom))
        self._list_surface = lst
        if self.index < self.offset:
            self.offset = self.index
        elif self.index >= self.offset + lst.height:
            self.offset = self.index - lst.height + 1
        self.offset = max(0, min(self.offset, max(0, len(self.view) - lst.height)))
        if not self.view:
            lst.text(1, 0, "(nothing here)" if not self.filter.value else "No matches", th.muted)
        for row in range(lst.height):
            i = self.offset + row
            if i >= len(self.view):
                break
            e, pos = self.view[i]
            sel = i == self.index
            base = th.highlight if sel else (th.info if e.is_dir else th.text)
            if e.hidden and not sel:
                base = th.muted
            lst.text(0, row, " " * (lst.width - 1), base if sel else None)
            icon = "  " if e.name == CHOOSE else ("▸ " if e.is_dir else "  ")
            x = lst.text(1, row, icon, base)
            label = e.name + ("/" if e.is_dir and e.name not in ("..", CHOOSE) else "")
            for chunk, matched in highlight_spans(truncate(label, lst.width - 14), pos):
                x = lst.text(x, row, chunk, base + ("bold underline" if matched else ""))
            if not e.is_dir:
                size = _human(e.size)
                lst.text(lst.width - 2 - len(size), row, size, base if sel else th.muted)
        scrollbar(lst, lst.width - 1, 0, lst.height, self.offset, lst.height, len(self.view))
        y = box.height - bottom
        if self.mode == "save":
            box.text(0, y, "Name ", th.accent if self.focus == "name" else th.muted)
            self.name.focused = self.focus == "name"
            self.name.draw(box.sub(5, y, box.width - 5, 1))
            y += 1
        if self.error:
            box.text(0, y, truncate("⚠ " + self.error, box.width), th.bad)


def pick_file(app: App, start=None, mode: str = "open", patterns: Iterable[str] = (),
              on_pick: Callable[[Path], object] | None = None, **kw) -> FilePicker:
    """Open a :class:`FilePicker` over the current scene."""
    fp = FilePicker(start, mode, patterns, on_pick, **kw)
    app.push(fp)
    return fp


__all__ = ["Command", "CommandPalette", "open_palette", "FilePicker", "pick_file", "Entry", "TextPrompt", "ask_text"]
