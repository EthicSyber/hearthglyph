"""Widget gallery and engine test bench.

Tabs: Controls (a validated form), Data (live table, tree, charts), Layout
(split panes and scrolling), Editor (TextArea), Inspector (every input event),
Colour & Unicode, Motion (easing, particles, text effects), Reader (Markdown, highlighted code
and a file picker), UI 2.0 (a menu bar, toolbar and right-click menus, windows, drag and drop,
the smaller controls). Switch tabs with the mouse, alt+1..9 or ctrl+pageup/pagedown; ctrl+p
opens the command palette.
"""
from __future__ import annotations

import math
import random
import time
from pathlib import Path

from ..errors import HearthErrorGroup, ValidationError
from ..term.anim import EASINGS, Gradient, Particles, draw_gradient, draw_wave, pulse, scramble, typewriter
from ..term import (BarChart, Checkbox, Column, Field, FocusGroup, Focus, Form, Key, LogView, Mouse, Paste,
                    ProgressBar, RadioGroup, Rect, Resize, Scene, ScrollView, Select, Slider, Sparkline, Spinner,
                    SplitPane, Style, Surface, Switch, Table, Tabs, TextArea, TextInput, Tree, TreeNode, gauge,
                    key_hints, panel, current_theme as theme)
from ..term import (CodeView, Command, DatePicker, Markdown, alert, open_palette, pick_file, set_theme)
from ..term.color import TRUECOLOR
from ..term.textfx import EffectText
from ..term.pixels import MODES, PixelCanvas, pixel_mode
from ..term.widgets.reader import language_for
from ..term.widgets import length, matches, number, required
from ..term import (Breadcrumbs, DragDrop, NumberBox, SortableList, ToggleGroup, Widget)
from ..term.chrome import Chrome
from ..term.windows import Desktop, Window

UI_NOTE = """UI 2.0, in one tab

Select text by dragging, double-click a word,
or shift+arrows. Ctrl+X cuts, Ctrl+G copies,
Ctrl+V pastes, Ctrl+L selects all.
Drag selected text to move it, or drag a card
from the board in here.
Right-click for the editing menu; F10 or a
click opens the menus above."""


class _Board(Widget):
    """Two sortable lists side by side, sharing a group."""
    can_focus = True

    def __init__(self):
        super().__init__()
        self.todo = SortableList(["trim the wicks", "fill the oil", "clean the glass", "check the posts"],
                                 group="ui")
        self.done = SortableList([], group="ui", empty="drop cards here")
        self.lists = [self.todo, self.done]

    def handle(self, ev) -> bool:
        return self.todo.handle(ev)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = theme()
        half = (s.width - 1) // 2
        s.text(0, 0, f" To do ({len(self.todo.items)})", th.title)
        s.text(half + 1, 0, f" Done ({len(self.done.items)})", th.title)
        self.todo.focused = self.focused
        self.todo.draw(s.sub(0, 1, half, max(1, s.height - 1)))
        self.done.draw(s.sub(half + 1, 1, max(1, s.width - half - 1), max(1, s.height - 1)))
        for y in range(s.height):
            s.text(half, y, "│", th.border)


class _Controls(Widget):
    """The smaller controls, tab between them."""
    can_focus = True

    def __init__(self):
        super().__init__()
        self.path = Breadcrumbs(["Road", "Hearthstead", "Bridge"])
        self.flame = ToggleGroup(["Low", "Mid", "High"], value="Mid")
        self.wick = NumberBox(2.5, low=0, high=10, step=0.5, decimals=1, unit="cm")
        self.group = FocusGroup(self.path, self.flame, self.wick)

    def handle(self, ev) -> bool:
        return self.group.handle(ev)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = theme()
        for w in self.group.widgets:
            w.focused = self.focused and w is self.group.current
        for y, (label, w) in enumerate((("path", self.path), ("flame", self.flame), ("wick", self.wick))):
            if 2 * y < s.height:
                s.text(0, 2 * y, f"{label:>5} ", th.muted)
                w.draw(s.sub(6, 2 * y, max(1, s.width - 6), 1))


class UiTab:
    """The UI 2.0 tab: menus and a toolbar from commands, windows, drag and drop, selection."""

    def __init__(self):
        self.app = None
        self.note = TextArea(UI_NOTE)
        self.board = _Board()
        self.controls = _Controls()
        self.desk = Desktop()
        self.desk.add(Window("Board", self.board, 47, 0, 42, 10))
        self.desk.add(Window("Controls", self.controls, 47, 10, 42, 8))
        self.desk.add(Window("Note", self.note, 1, 0, 45, 13))
        self.dnd = DragDrop(at=self._under)
        self.chrome = Chrome(self.commands, order=["Edit", "Window"],
                             tools=[("Cut", "✂"), ("Copy", "◫"), ("Paste", "▣"), "|", ("Next window", "⇄"),
                                    ("Tile", "▦"), ("Cascade", "◩")],
                             context=lambda x, y: self.chrome.entries("Edit") if self.note.contains(x, y) else None)

    def commands(self) -> list[Command]:
        sel = self.note.selection is not None
        app = self.app
        return [Command("Undo", lambda: self.note.handle(Key.parse("ctrl+z")), key="ctrl+z", group="Edit"),
                Command("Cut", lambda: app.copy(self.note.cut()), key="ctrl+x", group="Edit", enabled=sel),
                Command("Copy", lambda: app.copy(self.note.copy()), key="ctrl+g", group="Edit", enabled=sel),
                Command("Paste", lambda: self.note.insert(app.clipboard), key="ctrl+v", group="Edit",
                        enabled=bool(app and app.clipboard)),
                Command("Select all", self.note.select_all, key="ctrl+l", group="Edit"),
                Command("Next window", lambda: self.desk.next(), key="f7", group="Window"),
                Command("Tile", self.desk.tile, group="Window"),
                Command("Cascade", self.desk.cascade, group="Window")]

    def _under(self, x: int, y: int) -> list:
        win = self.desk.window_at(x, y)
        return [] if win is None else list(getattr(win.content, "lists", [win.content]))

    def handle(self, ev, app) -> bool:
        self.app = app
        if self.dnd.handle(ev):
            self.desk.let_go()
            return True
        if self.chrome.handle(ev, app):
            return True
        if isinstance(ev, Key) and ev == "escape" and self.note.selection is not None:
            self.note.clear_selection()                     # escape drops the selection first
            return True
        if isinstance(ev, Key):
            for c in self.commands():
                if c.key == str(ev) and c.enabled:
                    c.action()
                    return True
        return self.desk.handle(ev)

    def draw(self, s: Surface, full: Surface) -> None:
        body = self.chrome.draw(s)
        self.desk.draw(body)
        self.dnd.draw(full)
        self.chrome.draw_tips(full)

SAMPLE_CODE = '''from hearthglyph.term import App, Scene, Menu, panel

class Hello(Scene):
    def __init__(self):
        self.menu = Menu(["Fight", "Magic", "Run"])

    def handle(self, ev):
        return self.menu.handle(ev)

    def draw(self, s):
        box = panel(s, s.bounds.centered(20, 5), "Command", focus=True)
        self.menu.draw(box)

App(Hello()).run()
'''


READER_DOC = """# The Reader tab

This pane is the **Markdown** widget. It wraps to any width and understands *italic*,
**bold**, `inline code`, ~~strike~~ and [links](https://github.com/EthicSyber/hearthglyph).

## Try it

- Press `tab` to move focus between the document, the code and the divider.
- In the document, `]` and `[` jump between headings.
- Press `ctrl+p` and choose **Open a file in the Reader…** to browse with the file picker.
  Markdown files open here; everything else opens on the right, highlighted.

## What the code view knows

| Language | Highlights |
|----------|------------|
| Python   | keywords, strings, numbers, comments, decorators, names |
| JSON     | keys, strings, numbers, true/false/null |
| TOML/INI | sections, keys, strings |
| Shell    | commands, variables, flags, strings |

> Everything here is drawn by hearthglyph itself, with no dependencies.

```python
from hearthglyph.term import App, Markdown

class Docs(Scene):
    def __init__(self):
        self.doc = Markdown(open("README.md").read())
```
"""


def _source(rel: str) -> str:
    """A file from the hearthglyph package (shown in the code view)."""
    try:
        return (Path(__file__).resolve().parent.parent / rel).read_text("utf-8")
    except OSError:
        return "# (source not available)"


def _fs_tree() -> TreeNode:
    root = TreeNode("hearthglyph", expanded=True, icon="▣ ")
    for pkg, files in {"term": ["app.py", "buffer.py", "keys.py", "terminal.py", "tools.py"],
                       "cards": ["game.py", "builder.py", "tricks.py"], "realm": ["battle.py", "world.py"]}.items():
        node = root.add(pkg, expanded=pkg == "term")
        for f in files:
            node.add(f, icon="· ")
    root.add("lazy/", loader=lambda n: [TreeNode(f"generated_{i}.py", icon="· ") for i in range(4)])
    return root

EMBER = Gradient("#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a", "#5a2a14")
EASE_DEMO = ["linear", "in_quad", "out_cubic", "in_out_sine", "out_back", "out_elastic", "out_bounce", "step"]


class ShowcaseScene(Scene):
    animated = True
    mouse_moves = True                     # the UI 2.0 tab's tooltips follow the mouse

    def __init__(self):
        self.tabs = Tabs(["Controls", "Data", "Layout", "Editor", "Inspector", "Colour", "Motion", "Reader", "UI 2.0"])
        # --- controls tab: a form with validation
        self.result = LogView(50)
        self.form = Form([
            Field("name", "Name", TextInput(placeholder="your name"), [required, length(2, 30)]),
            Field("email", "Email", TextInput(placeholder="you@example.com"),
                  [required, matches(r"[^@\s]+@[^@\s]+\.\w+", "doesn't look like an email address")]),
            Field("password", "Password", TextInput(mask="•"), [length(8)], help="8 characters or more"),
            Field("age", "Age", TextInput(placeholder="optional"), [lambda v: number(13, 120, True)(v) if v else None]),
            Field("plan", "Plan", Select(["Free", "Pro", "Team", "Enterprise"])),
            Field("theme", "Theme", RadioGroup(["ember", "frost", "mono", "cyber", "brass"], horizontal=True)),
            Field("alerts", "Alerts", Switch("email me", True)),
            Field("volume", "Volume", Slider(0, 100, 60, step=5)),
            Field("terms", "Terms", Checkbox("I accept the terms"),
                  [lambda v: None if v else (_ for _ in ()).throw(ValidationError("you must accept"))]),
        ], on_submit=self._submitted, submit_label="Create account")
        # --- data tab
        self.table = Table([Column("pid", "PID", 7, "right"), Column("name", "Process", "2*"),
                            Column("cpu", "CPU", 8, "right", fmt=lambda v: f"{v:5.1f}%",
                                   ),
                            Column("mem", "Mem", 9, "right", fmt=lambda v: f"{v:,} MB")],
                           self._procs(), on_select=lambda r: self.app.toast(f"selected {r['name']}"))
        self.table.sort_by("cpu", reverse=True)
        self.filter = TextInput(placeholder="type to filter processes…",
                                on_change=lambda v: self.table.filter(v))
        self.tree = Tree(_fs_tree(), on_select=lambda n: self.app.toast(n.label) if not n.has_children else None)
        self.cpu = Sparkline([], maxlen=200)
        self.data_split = SplitPane(vertical=True, ratio=0.62)
        self.data_focus = FocusGroup(self.filter, self.table, self.tree, self.data_split)
        self.progress = ProgressBar(300, "sync", unit=" files")
        self.spin = Spinner("indexing", "dots")
        # --- layout tab
        self.outer = SplitPane(vertical=True, ratio=0.3)
        self.inner = SplitPane(vertical=False, ratio=0.5)
        self.scroll = ScrollView()
        self.calendar = DatePicker(on_select=lambda d: self.app.toast(f"picked {d:%A %d %B %Y}"))
        self.layout_focus = FocusGroup(self.outer, self.inner, self.scroll, self.calendar)
        # --- editor tab
        self.editor = TextArea(SAMPLE_CODE, line_numbers=True)
        self.editor_focus = FocusGroup(self.editor)
        # --- reader tab
        self.doc = Markdown(READER_DOC, on_link=lambda url: self.app.toast(url, "info", 3))
        self.code = CodeView(_source("term/anim.py"), path="anim.py")
        self.code_name = "hearthglyph/term/anim.py"
        self.reader_split = SplitPane(vertical=True, ratio=0.45)
        self.fxline = EffectText("Effects in markup: [wave]waving[/], [shake]shaking[/], "
                                 "[bold][pulse=#ff5a4a]pulsing[/][/], [rainbow]rainbow[/] and "
                                 "[scramble]scrambled[/].", cps=18)
        self.reader_focus = FocusGroup(self.doc, self.code, self.reader_split)
        # --- UI 2.0 tab
        self.ui = UiTab()
        # --- inspector
        self.events = LogView(300)
        self.t = 0.0
        self.sparks = Particles(rate=24, life=(0.6, 1.4), speed=(2.0, 5.0), angle=(240, 300), gravity=3.0,
                                colors=EMBER, glyphs="✦*•·", spread=(2.0, 0), seed=11)
        self.frames = 0
        self._fps_t = time.monotonic()
        self.fps = 0.0

    # ---------------------------------------------------------------- data
    @staticmethod
    def _procs() -> list[dict]:
        rng = random.Random(4)
        names = ["hearthd", "renderer", "keyparse", "sync-worker", "indexer", "shell", "editor", "compiler",
                 "fswatch", "audio", "netd", "cron", "logger", "browser", "notes", "ssh-agent"]
        return [dict(pid=1000 + i * 37, name=n, cpu=rng.uniform(0, 40), mem=rng.randint(12, 1800))
                for i, n in enumerate(names)]

    def _submitted(self, values: dict) -> None:
        shown = {k: ("•" * len(v) if k == "password" else v) for k, v in values.items()}
        self.result.add("[bold #7ccf6b]✔ submitted[/]")
        for k, v in shown.items():
            self.result.add(f"  [dim]{k}[/] {v!r}")

    # ---------------------------------------------------------------- input
    @property
    def focus(self) -> FocusGroup | None:
        return {1: self.data_focus, 2: self.layout_focus, 3: self.editor_focus, 7: self.reader_focus}.get(self.tabs.index)

    def commands(self) -> list[Command]:
        """What ctrl+p offers."""
        cmds = [Command(f"Go to {name}", (lambda i=i: self.tabs.select(i)), key=f"alt+{i + 1}", group="Tab")
                for i, name in enumerate(self.tabs.titles)]
        cmds += [Command(f"Theme: {name}", (lambda n=name: set_theme(n)), group="View") for name in ("ember", "frost", "mono", "cyber", "brass")]
        cmds += [
            Command("Open a file in the Reader…", self.open_file, hint="file picker", group="File"),
            Command("Submit the form", lambda: self.form.submit(), key="ctrl+s", group="Form"),
            Command("Toast hello", lambda: self.app.toast("Hello from the palette ✦", "good"), group="Demo"),
            Command("Fade to a fresh showcase", lambda: self.app.replace(ShowcaseScene(), transition="fade"),
                    group="Demo"),
            Command("Close the showcase", lambda: self.app.pop(self), key="esc"),
        ]
        return cmds

    def open_file(self) -> None:
        """Pick a file and show it in the Reader tab (Markdown rendered, code highlighted)."""
        def show(path: Path) -> None:
            try:
                text = path.read_text("utf-8", errors="replace")[:400_000]
            except OSError as e:
                alert(self.app, "Couldn't open", f"{path.name}: {e.strerror or e}")
                return
            self.tabs.select(7)
            if language_for(path.name) == "markdown":
                self.doc.set_text(text)
                self.reader_focus.focus(self.doc)
            else:
                self.code.set_text(text, language_for(path.name) or "")
                self.code_name = str(path)
                self.reader_focus.focus(self.code)
        pick_file(self.app, Path(__file__).resolve().parent.parent, on_pick=show)

    def handle(self, ev) -> bool:
        self._inspect(ev)
        if isinstance(ev, Key) and ev == "ctrl+p":
            open_palette(self.app, self.commands)
            return True
        if (isinstance(ev, Key) and ev == "escape" and not (self.tabs.index == 0 and self._select_open())
                and not (self.tabs.index == 8 and (self.ui.dnd.dragging or self.ui.note.selection))):
            self.app.pop(self)
            return True
        if self.tabs.handle(ev):
            return True
        if self.tabs.index == 8:
            return self.ui.handle(ev, self.app)
        if self.tabs.index == 0:
            before = self.form.errors
            handled = self.form.handle(ev)
            if self.form.errors is not before and self.form.errors:
                self.result.add(f"[#ff5a4a]✖ {len(self.form.errors)} problem(s):[/]")
                for e in self.form.errors.leaves():
                    self.result.add(f"  [dim]{e.field}:[/] {e.message}")
            return handled
        grp = self.focus
        return grp.handle(ev) if grp else False

    def _select_open(self) -> bool:
        return any(isinstance(f.widget, Select) and f.widget.open for f in self.form.fields)

    def _inspect(self, ev) -> None:
        if isinstance(ev, Key):
            mods = f" [dim]mods={ev.mods}[/]" if ev.mods else ""
            self.events.add(f"[#ffb36b]key[/]    {str(ev)!r}{mods}" + (f" text={ev.text!r}" if ev.text else ""))
        elif isinstance(ev, Mouse):
            if ev.action != "move":
                self.events.add(f"[#6fb8ff]mouse[/]  {ev.action} {ev.button} at ({ev.x},{ev.y})")
        elif isinstance(ev, Paste):
            self.events.add(f"[#b98cff]paste[/]  {len(ev.text)} chars: {ev.text[:40]!r}")
        elif isinstance(ev, Resize):
            self.events.add(f"[#e8c14c]resize[/] {ev.width}×{ev.height}")
        elif isinstance(ev, Focus):
            self.events.add(f"[dim]focus {'in' if ev.gained else 'out'}[/]")

    def update(self, dt: float) -> None:
        self.t += dt
        if self.tabs.index == 8:
            self.ui.chrome.update(dt)
        self.frames += 1
        now = time.monotonic()
        if now - self._fps_t >= 1:
            self.fps = self.frames / (now - self._fps_t)
            self.frames, self._fps_t = 0, now
        # live data
        for row in self.table.rows:
            row["cpu"] = max(0.0, min(99.9, row["cpu"] + random.uniform(-1.5, 1.5)))
        if int(self.t * 10) != int((self.t - dt) * 10):
            self.table._refresh()
        self.sparks.update(dt)
        self.cpu.push(50 + 35 * math.sin(self.t * 1.3) + random.uniform(-8, 8))
        if self.progress.done < 300:
            self.progress.advance(dt * 40)
        else:
            self.progress = ProgressBar(300, "sync", unit=" files")

    # ---------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        body = self.tabs.draw(s.sub(0, 0, W, H - 1))
        if self.tabs.index == 8:
            self.ui.app = self.app
            self.ui.draw(body, s)
        else:
            [self._controls, self._data, self._layout, self._editor, self._inspector, self._colour,
             self._motion, self._reader][self.tabs.index](body)
        hints = [("ctrl+p", "commands"), ("alt+1..9", "tabs"), ("tab", "next field"), ("esc", "back")]
        if self.tabs.index == 8:
            hints = [("f10", "menus"), ("f7", "next window"), ("ctrl+g", "copy"), ("ctrl+v", "paste"),
                     ("esc", "back")]
        if self.tabs.index == 0:
            hints = [("ctrl+p", "commands"), ("tab", "next field"), ("ctrl+s", "submit"), ("esc", "back")]
        key_hints(s, H - 1, hints, 1)
        if self.tabs.index == 0:
            self.form.draw_overlays(s)

    def _controls(self, s: Surface) -> None:
        left, right = Rect(0, 0, s.width, s.height).split_cols("3*", "2*", gap=1)
        self.form.draw(panel(s, left, "Sign up — every field is validated", focus=True).sub(1, 0))
        self.result.draw(panel(s, right, "Result").sub(1, 0))

    def _data(self, s: Surface) -> None:
        th = theme()
        a, b = self.data_split.draw(s)
        top, bottom = Rect(0, 0, a.width, a.height).split_rows(3, None)
        fbox = panel(a, top, "Filter", focus=self.filter.focused)
        fbox.fill(" ", Style.parse("on #241e1a"))
        self.filter.draw(fbox.sub(1, 0, fbox.width - 2, 1))
        self.table.draw(panel(a, bottom, f"Processes · {len(self.table.view)} shown · s sorts",
                              focus=self.table.focused))
        tr, ch = Rect(0, 0, b.width, b.height).split_rows(None, 11)
        self.tree.draw(panel(b, tr, "Tree · → expands", focus=self.tree.focused))
        c = panel(b, ch, "Charts")
        c.text(0, 0, "cpu", th.muted)
        self.cpu.draw(c.sub(4, 0, c.width - 4, 1))
        top5 = sorted(self.table.rows, key=lambda r: -r["cpu"])[:4]
        BarChart([(r["name"], round(r["cpu"], 1)) for r in top5], maximum=100, fmt="{:.1f}").draw(c.sub(0, 2, c.width, 4))
        self.progress.draw(c.sub(0, 7, c.width, 1))
        self.spin.draw(c.sub(0, 8, c.width, 1))

    def _layout(self, s: Surface) -> None:
        th = theme()
        left, right = self.outer.draw(s)
        p = panel(left, None, "Left pane")
        p.text(0, 0, "Drag the dividers", th.text)
        p.text(0, 1, "with the mouse, or", th.text)
        p.text(0, 2, "focus one (tab) and", th.text)
        p.text(0, 3, "use alt+arrows.", th.text)
        gauge(p, 0, 5, p.width, self.outer.ratio, 1, label=f"{self.outer.ratio:.0%}")
        top, bottom = self.inner.draw(right)
        q = panel(top, None, "Calendar · arrows, pgup/pgdn, enter", focus=self.calendar.focused)
        q.text(0, 0, f"{top.width}×{top.height} cells", th.muted)
        self.calendar.draw(q.sub(0, 1, min(q.width, DatePicker.WIDTH), min(q.height - 1, DatePicker.HEIGHT)))
        r = panel(bottom, None, "Scroll view · wheel or ↑↓ when focused", focus=self.scroll.focused)

        def paint(c: Surface) -> None:
            for i in range(80):
                c.markup(0, i, f"[dim]{i + 1:>3}[/]  line {i + 1} of a long document [#ffb36b]{'▮' * (i % 12)}[/]")
        self.scroll.draw(r, 80, paint)

    def _editor(self, s: Surface) -> None:
        self.editor_focus.focus(self.editor)
        p = panel(s, None, f"TextArea · line {self.editor.row + 1}, col {self.editor.col + 1} · ctrl+z undo",
                  focus=True)
        self.editor.draw(p)

    def _inspector(self, s: Surface) -> None:
        self.events.draw(panel(s, None, "Event inspector — press keys, click, scroll, paste, resize").sub(1, 0))

    def _colour(self, s: Surface) -> None:
        th = theme()
        left, right = Rect(0, 0, s.width, s.height).split_cols(None, None, gap=1)
        p = panel(s, left, "Colour")
        depth = self.app.term.depth
        p.text(0, 0, f"depth: {'truecolor' if depth == TRUECOLOR else depth}", th.muted)
        for x in range(p.width):
            r, g, b = _hsv(x / max(1, p.width - 1) + self.t * 0.05, 0.8, 1.0)
            p.text(x, 1, "▀", Style.parse(f"#{r:02x}{g:02x}{b:02x} on #{r // 3:02x}{g // 3:02x}{b // 3:02x}"))
        for i in range(16):
            p.text(i * 2, 2, "██", Style.parse(f"color{i}"))
        for i in range(min(p.width, 24)):
            p.text(i, 3, "█", Style.parse(f"color{232 + i}"))
        x = 0
        for attr in ("bold", "dim", "italic", "underline", "strike", "reverse"):
            x = p.text(x, 5, attr, attr) + 1
        p.markup(0, 6, "[link=https://example.com underline #6fb8ff]a clickable OSC 8 hyperlink[/]")
        p.text(0, 8, f"{self.fps:4.0f} fps · {self.app.screen.bytes_written // 1024} KiB written", th.muted)
        u = panel(s, right, "Unicode widths")
        u.text(0, 0, "wide:  漢字 カタカナ 한글", th.text)
        u.text(0, 1, "emoji: 😁 👽 🧱 🔥 👨‍👩‍👧 🇯🇵", th.text)
        u.text(0, 2, "vs16:  ♥️ ♠️  vs text: ♥ ♠", th.text)
        u.text(0, 3, "marks: é ñ ä (combining)", th.text)
        u.text(0, 4, "│edge│ ← should be straight:│", th.muted)
        if u.height > 7:                              # each pixel mode, to see which this font draws
            u.text(0, 6, f"pixels (PixelCanvas mode; this terminal: {pixel_mode()}):", th.muted)
            for i, mode in enumerate(("half", "quadrant", "sextant", "octant", "braille")):
                y = 7 + i * 4
                if y + 3 > u.height:
                    break
                u.text(0, y + 1, f"{mode:<9}", th.muted)
                self._pixels(u, 10, y, mode)

    def _pixels(self, s: Surface, x: int, y: int, mode: str) -> None:
        """A small night scene in one pixel mode, three rows of cells high: a moon, a hill and a
        line. It's laid out in cells, so every mode shows the same picture, only finer."""
        cols = min(24, max(0, s.width - x))
        c = PixelCanvas.for_cells(cols, 3, mode)
        if c.width == 0:
            return
        cw, ch = MODES[mode]

        def at(cx: float, cy: float) -> tuple[float, float]:              # cells → this mode's pixels
            return cx * cw, cy * ch
        c.fill("#14202e")
        mx, my = at(cols * 0.78, 1.2)
        c.circle(mx, my, 1.6 * cw, "#ffcf5a", fill=True)                   # 1.6 cells across, round
        c.circle(mx, my, 2.3 * cw, "#ffcf5a")
        c.polygon([at(0, 3), at(cols * 0.3, 0.7), at(cols * 0.62, 3)], "#6a7a8a")
        c.line(*at(0, 2.9), *at(cols - 0.5, 0.3), "#ff8c42")
        c.draw(s, x, y)

    def _reader(self, s: Surface) -> None:
        a, b = self.reader_split.draw(s)
        self.doc.draw(panel(a, None, "Markdown · ] next heading", focus=self.doc.focused).sub(1, 0))
        name = self.code_name if len(self.code_name) < b.width - 12 else "…" + self.code_name[-(b.width - 14):]
        self.code.draw(panel(b, None, f"{name} · ctrl+p → open a file", focus=self.code.focused))

    def _motion(self, s: Surface) -> None:
        th = theme()
        left, right = Rect(0, 0, s.width, s.height).split_cols("3*", "2*", gap=1)
        p = panel(s, left, "Easing · hearthglyph.term.anim")
        span = max(4, p.width - 16)
        for i, name in enumerate(EASE_DEMO):
            if i >= p.height:
                break
            k = (self.t * 0.5) % 1.4
            pos = EASINGS[name](min(1.0, k))
            p.text(0, i, f"{name:<12}", th.muted)
            p.text(13, i, "·" * span, "#3a3028")
            p.text(13 + max(0, min(span - 1, round(pos * (span - 1)))), i, "●", pulse("#ffcf5a", "#ff8c42", self.t))
        q = panel(s, right, "Text and particles")
        draw_gradient(q, 0, 0, "HEARTHGLYPH", EMBER, offset=self.t * 0.5, span=8)
        q.text(0, 1, scramble("decoding the signal", self.t % 4, 1.5, seed=5), th.text)
        q.text(0, 2, typewriter("typed as you watch…", self.t % 4, cps=12), th.text)
        draw_wave(q, 0, 4, "~ ripple ~", self.t, style="#6fb8ff")
        if q.height > 9:                                  # effect markup (hearthglyph.term.textfx)
            line = self.fxline
            line.t = self.t % (line.length + 3)
            line.draw(q, 0, 6, width=max(10, q.width), spacing=2)
        self.sparks.x, self.sparks.y = q.width // 2, q.height - 2
        self.sparks.draw(q)


def _hsv(h: float, s: float, v: float) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h % 1, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


__all__ = ["ShowcaseScene", "HearthErrorGroup"]
