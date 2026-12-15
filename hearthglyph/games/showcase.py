"""Widget gallery and engine test bench.

Tabs: Controls (a validated form), Data (live table, tree, charts), Layout
(split panes and scrolling), Editor (TextArea), Inspector (every input event),
Colour & Unicode, Motion (easing, particles, text effects). Switch tabs with the mouse,
alt+1..7 or ctrl+pageup/pagedown.
"""
from __future__ import annotations

import math
import random
import time

from ..errors import HearthErrorGroup, ValidationError
from ..term.anim import EASINGS, Gradient, Particles, draw_gradient, draw_wave, pulse, scramble, typewriter
from ..term import (BarChart, Checkbox, Column, Field, FocusGroup, Focus, Form, Key, LogView, Mouse, Paste,
                    ProgressBar, RadioGroup, Rect, Resize, Scene, ScrollView, Select, Slider, Sparkline, Spinner,
                    SplitPane, Style, Surface, Switch, Table, Tabs, TextArea, TextInput, Tree, TreeNode, gauge,
                    key_hints, panel, current_theme as theme)
from ..term.color import TRUECOLOR
from ..term.widgets import length, matches, number, required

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

    def __init__(self):
        self.tabs = Tabs(["Controls", "Data", "Layout", "Editor", "Inspector", "Colour", "Motion"])
        # --- controls tab: a form with validation
        self.result = LogView(50)
        self.form = Form([
            Field("name", "Name", TextInput(placeholder="your name"), [required, length(2, 30)]),
            Field("email", "Email", TextInput(placeholder="you@example.com"),
                  [required, matches(r"[^@\s]+@[^@\s]+\.\w+", "doesn't look like an email address")]),
            Field("password", "Password", TextInput(mask="•"), [length(8)], help="8 characters or more"),
            Field("age", "Age", TextInput(placeholder="optional"), [lambda v: number(13, 120, True)(v) if v else None]),
            Field("plan", "Plan", Select(["Free", "Pro", "Team", "Enterprise"])),
            Field("theme", "Theme", RadioGroup(["ember", "frost", "mono"], horizontal=True)),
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
        self.layout_focus = FocusGroup(self.outer, self.inner, self.scroll)
        # --- editor tab
        self.editor = TextArea(SAMPLE_CODE, line_numbers=True)
        self.editor_focus = FocusGroup(self.editor)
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
        return {1: self.data_focus, 2: self.layout_focus, 3: self.editor_focus}.get(self.tabs.index)

    def handle(self, ev) -> bool:
        self._inspect(ev)
        if isinstance(ev, Key) and ev == "escape" and not (self.tabs.index == 0 and self._select_open()):
            self.app.pop(self)
            return True
        if self.tabs.handle(ev):
            return True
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
        [self._controls, self._data, self._layout, self._editor, self._inspector, self._colour,
         self._motion][self.tabs.index](body)
        hints = [("alt+1..7", "tabs"), ("tab", "next field"), ("esc", "back")]
        if self.tabs.index == 0:
            hints = [("tab", "next field"), ("ctrl+s", "submit")] + hints[:1] + hints[2:]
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
        q = panel(top, None, "Top-right pane")
        q.text(0, 0, f"{top.width}×{top.height} cells", th.muted)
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
        self.sparks.x, self.sparks.y = q.width // 2, q.height - 2
        self.sparks.draw(q)


def _hsv(h: float, s: float, v: float) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h % 1, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


__all__ = ["ShowcaseScene", "HearthErrorGroup"]
