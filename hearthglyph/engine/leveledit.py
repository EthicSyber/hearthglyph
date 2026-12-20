"""The level editor: paint a text level, set its details, and play it on the spot.

A level is rows of characters, each one a tile or a thing, under a few ``; key: value`` lines of
details (its name, its sky, a par time...). :class:`LevelFile` reads and writes that format;
:class:`LevelEditor` edits it with the toolkit's :class:`~hearthglyph.term.GridEditor` (every
painting tool, the mouse, undo), checks it as you go, and plays it with F5 (from the start) or F6
(from the cursor) through the game's own ``playtest`` function, coming back when the game says so.

The characters it offers are :class:`Brush` es: the platformer set (:data:`PLATFORMER_BRUSHES`)
matches ``hearthglyph new --template platformer``; a game passes its own for anything more.

    LevelEditor("level.txt", brushes=PLATFORMER_BRUSHES,
                playtest=lambda text, back: Game(level_text=text, back=back))
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from ..term import (Command, GridEditor, Key, Rect, Scene, Surface, alert, ask_text, confirm, key_hints,
                    open_palette, panel, pick_file)
from ..term import current_theme as theme
from ..term.chrome import Chrome
from ..term.store import atomic_write
from ..term.width import truncate

EMPTY = " "


# ------------------------------------------------------------------------------- brushes
@dataclass(frozen=True)
class Brush:
    """One character a level can hold.

    :param char: the character in the file
    :param name: what it is ("ground", "a walker")
    :param glyph: how the editor shows it (the character itself unless given)
    :param style: its colour
    :param unique: there's only one (the start): painting it moves it
    :param required: a level needs at least one (the start, the flag)
    """
    char: str
    name: str
    glyph: str | None = None
    style: str | None = None
    unique: bool = False
    required: bool = False

    def __post_init__(self):
        if len(self.char) != 1 or self.char in "\n;":
            raise HearthValueError(f"a brush is one character (not a newline or ;), got {self.char!r}",
                                   value=self.char)

    @property
    def shown(self) -> str:
        return (self.glyph or self.char)[:1]


#: The platformer template's characters (and Ember Climb's first ones).
PLATFORMER_BRUSHES: tuple[Brush, ...] = (
    Brush("#", "ground", "█", "#8a7060"),
    Brush("=", "a ledge to jump up through", "▔", "#c8a060"),
    Brush("@", "the start", "@", "bold #ffd27a", unique=True, required=True),
    Brush("G", "the flag", "⚑", "bold #ffd27a", required=True),
    Brush("$", "a coin", "$", "bold #ffd24a"),
    Brush("e", "a walker", "ᴥ", "bold #c070e0"),
    Brush("^", "spikes", "▲", "#e05050"),
    Brush("M", "a lift that goes across", "▀", "#c8a060"),
    Brush("C", "a checkpoint", "╽", "#7fbf7f"),
)


# ---------------------------------------------------------------------------------- files
@dataclass
class LevelFile:
    """A text level: ``meta`` (the ``; key: value`` lines at the top, in order) and ``rows``."""
    rows: list[str] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)

    @classmethod
    def parse(cls, text: str) -> "LevelFile":
        """Read a level's text. Detail lines come first; blank rows at the end are dropped."""
        meta: dict[str, str] = {}
        rows: list[str] = []
        for line in text.replace("\r\n", "\n").split("\n"):
            if not rows and line.startswith(";"):
                key, _, value = line[1:].partition(":")
                if key.strip():
                    meta[key.strip()] = value.strip()
            else:
                rows.append(line.rstrip())
        while rows and not rows[-1]:
            rows.pop()
        return cls(rows, meta)

    @classmethod
    def load(cls, path: Any) -> "LevelFile":
        """:raises StorageError: the file can't be read"""
        path = Path(path)
        try:
            return cls.parse(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except UnicodeDecodeError as e:
            raise CorruptSaveError(f"{path.name} isn't a text level", cause=e, path=str(path)) from e

    def text(self) -> str:
        """The level as text (rows without trailing spaces)."""
        head = "".join(f"; {k}: {v}\n" for k, v in self.meta.items())
        return head + "".join(r.rstrip() + "\n" for r in self.rows)

    def save(self, path: Any) -> Path:
        """Write it safely (a crash leaves the old file).

        :raises StorageError: it can't be written
        """
        try:
            return atomic_write(path, self.text())
        except OSError as e:
            raise StorageError(f"couldn't save {Path(path).name}", cause=e, path=str(path)) from e

    @property
    def width(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    def grid(self) -> list[list[str]]:
        """The rows padded to one width, as lists of characters."""
        w = max(self.width, 1)
        return [list(r.ljust(w)) for r in (self.rows or [""])]

    def find(self, char: str) -> list[tuple[int, int]]:
        """Where ``char`` is, as ``(column, row)``, row by row."""
        return [(x, y) for y, r in enumerate(self.rows) for x, ch in enumerate(r) if ch == char]


def blank_level(width: int = 100, height: int = 14) -> LevelFile:
    """A level with two rows of ground, the start at the left and the flag at the right."""
    if width < 8 or height < 5:
        raise HearthValueError(f"a level is at least 8×5, not {width}×{height}")
    rows = [EMPTY * width for _ in range(height - 3)]
    rows.append((EMPTY * 2 + "@").ljust(width - 4) + "G")
    rows += ["#" * width] * 2
    return LevelFile([r.rstrip() for r in rows], {"name": "New level"})


def check_level(level: LevelFile, brushes: Sequence[Brush]) -> list[str]:
    """What's wrong with a level: ``"error: ..."`` (it can't be played) and ``"warning: ..."``."""
    out = []
    known = {b.char for b in brushes} | {EMPTY}
    for b in brushes:
        n = len(level.find(b.char))
        if b.required and n == 0:
            out.append(f"error: no {b.name} ({b.char})")
        if b.unique and n > 1:
            out.append(f"error: {n} of {b.name} ({b.char}): there should be one")
    if not level.rows:
        out.append("error: the level is empty")
    strange: dict[str, tuple[int, int]] = {}
    for y, r in enumerate(level.rows):
        for x, ch in enumerate(r):
            if ch not in known:
                strange.setdefault(ch, (x, y))
    for ch, (x, y) in strange.items():
        out.append(f"warning: {ch!r} at {x},{y} isn't one of this game's characters")
    return out


# --------------------------------------------------------------------------------- editor
Playtest = Callable[[str, Callable[[], None]], Scene]


class LevelEditor(Scene):
    """Edit one text level.

    :param path: the file to open (a new level if it doesn't exist yet, or with None)
    :param brushes: the characters on offer (the first ten are on the number keys);
        :data:`PLATFORMER_BRUSHES` unless given
    :param playtest: ``fn(text, back) -> Scene``: a scene playing the level's text, which calls
        ``back()`` to come back to the editor
    :param fields: details the editor offers, as ``(key, label)`` or ``(key, label, choices)``
    :param starters: levels to start from, ``{name: text}`` ("Start from The Hearth")
    :param level: a :class:`LevelFile` to start with instead of the file
    """
    mouse_moves = True                         # the toolbar's tooltips follow the mouse
    new_size = "100x14"                        # offered for a new level

    def __init__(self, path: "str | Path | None" = None, brushes: Sequence[Brush] | None = None,
                 playtest: Playtest | None = None, fields: Sequence[tuple] = (("name", "Name"),),
                 starters: dict[str, str] | None = None, level: LevelFile | None = None,
                 title: str = "Level editor"):
        brushes = PLATFORMER_BRUSHES if brushes is None else brushes
        if not brushes:
            raise HearthValueError("a level editor needs at least one brush")
        self.brushes = list(brushes)
        self.by_char = {b.char: b for b in self.brushes}
        self.playtest_fn = playtest
        self.fields = [tuple(f) for f in fields]
        self.starters = dict(starters or {})
        self.title = title
        self.path: Path | None = Path(path) if path is not None else None
        self.meta: dict[str, str] = {}
        self.chrome = Chrome(self.commands, order=["File", "Edit", "Brushes", "Paint", "Level", "Test"],
                             tools=[("Open", "⌂"), ("Save", "↓"), "|", ("Undo", "↶"), ("Redo", "↷"), "|",
                                    ("Play it from here", "▷"), ("Play it", "▶"), ("Check for problems", "✓")],
                             context=self._context)
        self.problems: list[str] = []
        self.open_error: str | None = None
        self.playing = False
        self._touched: list[tuple[int, int]] = []
        self.grid = GridEditor(1, 1, EMPTY, render=self._render, on_change=self._changed)
        self.grid.focused = True
        self.grid.brush = self.brushes[0].char
        if level is not None:
            self.use(level)
        elif self.path is not None and self.path.exists():
            try:
                self.use(LevelFile.load(self.path))
            except HearthglyphException as e:
                self.use(self.blank(*_size(self.new_size)))
                self.open_error = e.describe()
        else:
            self.use(self.blank(*_size(self.new_size)))

    # ------------------------------------------------------------------- data
    def use(self, level: LevelFile, path: Path | None | bool = False) -> None:
        """Edit ``level`` (and, given ``path``, save to it from now on)."""
        if path is not False:
            self.path = path
        self.meta = dict(level.meta)
        self.grid.load(level.grid())
        self.grid.ox = self.grid.oy = 0
        start = level.find("@")
        self.grid.move_to(*(start[0] if start else (0, 0)))
        self.grid.history.mark_saved()
        self._touched = []
        self.check()

    def level(self) -> LevelFile:
        """The level as it is now."""
        return LevelFile(["".join(r).rstrip() for r in self.grid.rows()], dict(self.meta))

    def text(self) -> str:
        return self.level().text()

    def blank(self, width: int, height: int) -> LevelFile:
        """A new level of this size (:func:`blank_level`; editors for other games give their own)."""
        return blank_level(width, height)

    def problems_of(self, level: LevelFile) -> list[str]:
        """What's wrong with a level (:func:`check_level`; editors can check more)."""
        return check_level(level, self.brushes)

    def check(self) -> list[str]:
        self.problems = self.problems_of(self.level())
        return self.problems

    @property
    def errors(self) -> list[str]:
        return [p[7:] for p in self.problems if p.startswith("error: ")]

    @property
    def dirty(self) -> bool:
        return self.grid.history.dirty

    @property
    def brush(self) -> Brush | None:
        return self.by_char.get(self.grid.brush)

    def _changed(self, cells) -> None:
        self._touched = list(cells)
        self.problems = self.problems_of(self.level())

    def _render(self, value: str, x: int, y: int):
        b = self.by_char.get(value)
        if b is not None:
            return b.shown, b.style
        if value == EMPTY:
            return ("·" if x % 10 == 0 and y % 2 == 0 else " "), "#3a4048"
        return value, "bold #ff5a4a"

    # ------------------------------------------------------------------ edits
    def choose(self, char: str) -> None:
        """Paint with this character from now on."""
        if char not in self.by_char:
            raise HearthValueError(f"{char!r} isn't one of the brushes", value=char)
        self.grid.brush = char

    def cycle(self, by: int) -> None:
        chars = [b.char for b in self.brushes]
        i = chars.index(self.grid.brush) if self.grid.brush in chars else 0
        self.grid.brush = chars[(i + by) % len(chars)]

    def paint(self, x: int | None = None, y: int | None = None) -> int:
        """Paint the brush at a cell (the cursor's). A one-of-a-kind brush moves there, as one
        change to undo."""
        x = self.grid.x if x is None else x
        y = self.grid.y if y is None else y
        b = self.brush
        if b is None or not b.unique:
            return self.grid.paint_at(x, y)
        old = [(cx, cy) for cx, cy in self.level().find(b.char) if (cx, cy) != (x, y)]
        with self.grid.history.group(f"move {b.name}"):
            self.grid.paint_many(old, EMPTY, mirror=False)
            changed = self.grid.paint_many([(x, y)], b.char, mirror=False)
        return changed + len(old)

    def _keep_unique(self) -> None:
        """After a stroke or a shape, a one-of-a-kind character stays where it went last."""
        if not self._touched:
            return
        touched, self._touched = set(self._touched), []
        level = self.level()
        for b in self.brushes:
            if not b.unique:
                continue
            spots = level.find(b.char)
            if len(spots) > 1:
                keep = next((p for p in reversed(spots) if p in touched), spots[-1])
                self.grid.paint_many([p for p in spots if p != keep], EMPTY, f"keep one {b.name}", mirror=False)

    def set_detail(self, key: str, value: str) -> None:
        """Set one of the level's details (undoable); an empty value removes it."""
        old = dict(self.meta)
        new = dict(self.meta)
        if value.strip():
            new[key] = value.strip()
        else:
            new.pop(key, None)
        if new == old:
            return

        def put(m):
            self.meta = dict(m)
        self.grid.history.do(f"change the {key}", lambda: put(new), lambda: put(old))

    def edit_field(self, key: str, label: str, choices: Sequence[str] = ()) -> None:
        if choices:
            open_palette(self.app, [Command(c, (lambda c=c: self.set_detail(key, c)), group=label,
                                            hint="now" if self.meta.get(key) == c else "") for c in choices])
            return
        ask_text(self.app, label, f"The level's {label.lower()}", lambda t: self.set_detail(key, t),
                 value=self.meta.get(key, ""))

    def resize(self) -> None:
        def go(text: str) -> None:
            self.resize_to(*_size(text))
        ask_text(self.app, "Resize", "Width x height (rows come and go at the top)", go,
                 value=f"{self.grid.width}x{self.grid.height}", validate=_size)

    def resize_to(self, width: int, height: int) -> None:
        """Change the size (undoable). Columns come and go at the right, rows at the top, so the
        ground stays where it is."""
        g = self.grid
        old = g.rows()
        rows = [r[:width] + [EMPTY] * (width - len(r)) for r in old]
        if height > len(rows):
            rows = [[EMPTY] * width for _ in range(height - len(rows))] + rows
        else:
            rows = rows[len(rows) - height:]
        if rows == old:
            return
        g.history.do(f"resize to {width}×{height}", lambda: g.load(rows, True), lambda: g.load(old, True))

    # ------------------------------------------------------------- files
    def save(self, then: Callable[[], Any] | None = None) -> None:
        if self.path is None:
            name = (self.meta.get("name") or "level").lower().replace(" ", "-") + ".txt"
            pick_file(self.app, Path.cwd(), mode="save", name=name,
                      on_pick=lambda p: (setattr(self, "path", Path(p)), self.save(then)))
            return
        try:
            self.level().save(self.path)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.grid.history.mark_saved()
        n = len(self.errors)
        self.app.toast(f"Saved {self.path.name}" + (f" · {n} problem{'s' * (n > 1)}" if n else ""),
                       "warn" if n else "good", 2)
        if then:
            then()

    def open(self, path: Path) -> None:
        try:
            self.use(LevelFile.load(path), Path(path))
        except HearthglyphException as e:
            alert(self.app, "Couldn't open", e.describe())

    def choose_file(self) -> None:
        self._unless_dirty(lambda: pick_file(self.app, self.path.parent if self.path else Path.cwd(),
                                             patterns=["*.txt"], on_pick=self.open))

    def new(self) -> None:
        def make(text: str) -> None:
            self.use(self.blank(*_size(text)), None)
        self._unless_dirty(lambda: ask_text(self.app, "New level", "Width x height", make, value=self.new_size,
                                            validate=_size))

    def start_from(self, name: str) -> None:
        self._unless_dirty(lambda: self.use(LevelFile.parse(self.starters[name]), None))

    def _unless_dirty(self, action: Callable[[], Any]) -> None:
        if self.dirty:
            confirm(self.app, "Unsaved changes", "Discard the changes to this level?", action, yes="Discard",
                    no="Keep editing")
        else:
            action()

    def quit(self) -> None:
        self._unless_dirty(lambda: self.app.pop(self))

    # ----------------------------------------------------------- playtest
    def playtest(self, here: bool = False) -> bool:
        """Play the level (from the cursor with ``here``: the start moves there for this run).
        False if it can't be played yet."""
        if self.playtest_fn is None:
            alert(self.app, "Can't play", "This editor has no game to play the level in.")
            return False
        self.check()
        level = self.level()
        if here:
            x, y = self.grid.x, self.grid.y
            starts = [b.char for b in self.brushes if b.unique]
            rows = [list(r.ljust(level.width)) for r in level.rows]
            for ch in starts[:1]:
                for cx, cy in level.find(ch):
                    rows[cy][cx] = EMPTY
                rows[y][x] = ch
            level = LevelFile(["".join(r).rstrip() for r in rows], level.meta)
        errors = [p for p in self.problems_of(level) if p.startswith("error: ")]
        if errors:
            alert(self.app, "Can't play yet", "Fix these first:\n\n" + "\n".join("• " + e[7:] for e in errors))
            return False
        try:
            scene = self.playtest_fn(level.text(), self.back)
        except HearthglyphException as e:
            alert(self.app, "Can't play yet", e.describe())
            return False
        self.playing = True
        self.app.push(scene)
        return True

    def back(self) -> None:
        """Come back from a playtest (whatever it pushed on top)."""
        self.playing = False
        if self.app is not None and self in self.app.stack:
            while self.app.scene is not self:
                self.app.pop()

    # --------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        c = [
            Command("Save", self.save, key="ctrl+s", group="File"),
            Command("Open…", self.choose_file, key="ctrl+o", group="File"),
            Command("New level…", self.new, key="ctrl+n", group="File"),
            Command("Play it", self.playtest, key="f5", group="Test"),
            Command("Play it from here", lambda: self.playtest(here=True), key="f6", group="Test",
                    hint="starts at the cursor"),
            Command("Check for problems", self._show_problems, group="Test"),
        ]
        for i, b in enumerate(self.brushes):
            c.append(Command(f"Paint {b.name}", (lambda ch=b.char: self.choose(ch)), group="Brushes",
                             key=str((i + 1) % 10) if i < 10 else None, hint=f"{b.shown}  {b.char!r}"))
        for f in self.fields:
            key, label = f[0], f[1]
            choices = f[2] if len(f) > 2 else ()
            c.append(Command(f"{label}…", (lambda key=key, label=label, ch=choices: self.edit_field(key, label, ch)),
                             group="Level", hint=truncate(self.meta.get(key, ""), 24)))
        c += [
            Command("Resize…", self.resize, group="Level"),
            Command("Undo " + (self.grid.history.undo_label or ""), self.grid.history.undo, key="ctrl+z",
                    group="Edit", enabled=self.grid.history.can_undo),
            Command("Redo " + (self.grid.history.redo_label or ""), self.grid.history.redo, key="ctrl+y",
                    group="Edit", enabled=self.grid.history.can_redo),
            *self.grid.paint_commands("Paint"),
        ]
        c += [Command(f"Start from {name}", (lambda n=name: self.start_from(n)), group="Examples")
              for name in self.starters]
        c.append(Command("Quit", self.quit, key="q", group="File"))
        return c

    def _show_problems(self) -> None:
        self.check()
        body = "\n".join("• " + p.replace("error: ", "✖ ").replace("warning: ", "⚠ ") for p in self.problems)
        alert(self.app, "Check", body or "No problems found.")

    def _context(self, x: int, y: int):
        """Right-click off the level: the usual few (on it, a right-click picks up that brush)."""
        if self.grid.contains(x, y):
            return None
        return self.chrome.entries(where=lambda c: c.label.split(" ")[0] in ("Undo", "Redo", "Save", "Play"))

    def handle(self, ev) -> bool:
        if self.chrome.handle(ev, self.app):
            return True
        if isinstance(ev, Key):
            k = str(ev)
            keys = {"ctrl+p": lambda: open_palette(self.app, self.commands), "ctrl+s": self.save,
                    "ctrl+o": self.choose_file, "ctrl+n": self.new, "f5": self.playtest,
                    "f6": lambda: self.playtest(here=True), "q": self.quit, "b": self.pick_brush,
                    "[": lambda: self.cycle(-1), "]": lambda: self.cycle(1), "p": self.details}
            if k in keys and not (k == "q" and self.grid.anchor):
                keys[k]()
                return True
            if len(k) == 1 and k.isdigit():
                i = (int(k) - 1) % 10
                if i < len(self.brushes):
                    self.grid.brush = self.brushes[i].char
                return True
            if k == "space" and self.grid.anchor is None and self.brush is not None and self.brush.unique:
                self.paint()
                return True
        return self.grid.handle(ev)

    def pick_brush(self) -> None:
        open_palette(self.app, [Command(f"{b.shown}  {b.name}", (lambda ch=b.char: self.choose(ch)), group="Brush",
                                        hint=repr(b.char)) for b in self.brushes])

    def details(self) -> None:
        if not self.fields:
            return
        open_palette(self.app, [Command(f"{f[1]}…", (lambda f=f: self.edit_field(f[0], f[1], f[2] if len(f) > 2
                                                                                  else ())), group="Level",
                                        hint=truncate(self.meta.get(f[0], ""), 30)) for f in self.fields])

    def update(self, dt: float) -> None:
        if self.chrome.update(dt) and self.app is not None:
            self.app.dirty = True
        if not self.grid.busy:
            self._keep_unique()
        if self.open_error and self.app is not None:
            msg, self.open_error = self.open_error, None
            alert(self.app, "Couldn't open", msg)

    def on_resume(self) -> None:
        self.playing = False

    # ---------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        full = s
        s = self.chrome.draw(s)
        W, H = s.width, s.height
        side = self.side_width(W)
        name = (self.path.name if self.path else "new level") + (" *" if self.dirty else "")
        box = panel(s, Rect(0, 0, W - side, H - 1), f"{self.title} · {name}", focus=True,
                    footer=f"{self.grid.x},{self.grid.y} of {self.grid.width}×{self.grid.height} · {self.grid.status()}")
        self.grid.draw(box)
        if side >= 14:
            self.draw_side(s, Rect(W - side, 0, side, H - 1))
        key_hints(s, H - 1, self.hints(), 1)
        self.chrome.draw_tips(full)

    def side_width(self, width: int) -> int:
        """How wide the panel beside the level is."""
        return min(30, max(0, width - 30))

    def hints(self) -> list[tuple[str, str]]:
        """The keys shown along the bottom."""
        return [("1-9", "brush"), ("space", "paint"), ("x", "erase"), ("r", "rect"), ("f", "fill"),
                ("p", "details"), ("f5", "play"), ("f6", "from here"), ("ctrl+s", "save"), ("f10", "menus"),
                ("ctrl+p", "all")]

    def draw_side(self, s: Surface, area: Rect) -> None:
        """The panel beside the level: the brushes, what's under the cursor, any problems."""
        self._sidebar(panel(s, area, self.meta.get("name") or "Level", focus=False))

    def _sidebar(self, b: Surface) -> None:
        th = theme()
        y = 0
        for i, br in enumerate(self.brushes):
            if y >= b.height - 6:
                break
            on = br.char == self.grid.brush
            num = str((i + 1) % 10) if i < 10 else " "
            b.text(0, y, ("▶" if on else " ") + num, th.accent if on else th.muted)
            b.text(3, y, br.shown, br.style)
            b.text(5, y, truncate(br.name, b.width - 5), th.title if on else th.text)
            y += 1
        y += 1
        here = self.grid.cells[self.grid.y][self.grid.x]
        hb = self.by_char.get(here)
        b.text(0, y, truncate("here: " + (hb.name if hb else "empty" if here == EMPTY else repr(here)), b.width),
               th.muted)
        y += 1
        errors = [p[7:] for p in self.problems if p.startswith("error: ")]
        warns = [p[9:] for p in self.problems if p.startswith("warning: ")]
        if not self.problems and y < b.height:
            b.text(0, y, "✓ ready to play", th.good)
        for msg, st, mark in [(e, th.bad, "✖ ") for e in errors] + [(w, th.warn, "⚠ ") for w in warns]:
            if y >= b.height:
                break
            b.text(0, y, truncate(mark + msg, b.width), st)
            y += 1


def _size(text: str) -> tuple[int, int]:
    parts = text.lower().replace("×", "x").replace(" ", "").split("x")
    try:
        w, h = int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        raise HearthValueError("type it like 100x14") from None
    if not (8 <= w <= 2000 and 5 <= h <= 200):
        raise HearthValueError("from 8x5 up to 2000x200")
    return w, h


__all__ = ["Brush", "PLATFORMER_BRUSHES", "LevelFile", "LevelEditor", "blank_level", "check_level"]
