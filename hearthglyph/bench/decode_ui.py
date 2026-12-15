"""The ``hearthglyph decode`` screen: input, a recipe of steps, and the output of the chosen step.

Every change runs the recipe again, so you see what each step does as you build it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..errors import HearthKeyError, StorageError, ValidationError
from ..term import (App, CodeView, Command, HexView, Keymap, Scene, Store, TextArea, ask_text, key_hints,
                    open_palette, panel, pick_file)
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import display_width, truncate
from .decode import OPS, DecodeError, Recipe, Step, as_text, describe, magic

__all__ = ["DecodeScene", "RecipeBook", "run_decode"]

LIVE_LIMIT = 4 * 1024 * 1024           # larger inputs run when asked (ctrl+r), not on every key


class RecipeBook:
    """Saved recipes, by name, kept in hearthglyph's data folder."""

    def __init__(self, store: Store | None = None):
        self.store = store or Store("hearthglyph")
        try:
            data = self.store.load("decode-recipes", default={})
        except StorageError:
            data = {}
        self.recipes: dict[str, dict] = data if isinstance(data, dict) else {}

    def names(self) -> list[str]:
        return sorted(self.recipes, key=str.lower)

    def get(self, name: str) -> Recipe:
        return Recipe.from_json(self.recipes[name])

    def put(self, recipe: Recipe, name: str) -> None:
        recipe.name = name
        self.recipes[name] = recipe.to_json()
        self.store.save("decode-recipes", self.recipes)

    def delete(self, name: str) -> None:
        self.recipes.pop(name, None)
        self.store.save("decode-recipes", self.recipes)


class DecodeScene(Scene):
    """Input on top, the recipe on the left, the chosen step's output on the right.

    ``tab`` moves between them. ``ctrl+n`` (or ``a`` in the recipe) adds a step. In the recipe:
    enter changes its settings, space switches it off and on, ``delete`` removes it, alt+↑/↓ moves
    it. Anywhere: ``ctrl+g``
    magic (work out the recipe), ``ctrl+s``/``ctrl+o`` save and open recipes, ``ctrl+y`` copy the
    output, ``ctrl+w`` write it to a file, ``ctrl+x`` start again; ``h`` in the output switches
    between text and hex.
    """

    def __init__(self, data: "bytes | str" = b"", recipe: "Recipe | str | None" = None, name: str = "",
                 book: RecipeBook | None = None):
        if isinstance(data, str):
            data = data.encode("utf-8")
        self.book = book or RecipeBook()
        self.recipe = Recipe.parse(recipe) if isinstance(recipe, str) else (recipe or Recipe())
        self.name = name
        self.binary_input: bytes | None = None
        try:
            text = data.decode("utf-8")
            if "\x00" in text:
                raise UnicodeDecodeError("utf-8", data, 0, 1, "NUL")
        except UnicodeDecodeError:
            self.binary_input, text = bytes(data), ""
        self.input = TextArea(text, on_change=lambda _t: self._changed(), read_only=self.binary_input is not None)
        self.focus = "input" if not data else "recipe"
        self.selected = max(0, len(self.recipe) - 1)
        self.show_hex = False
        self.result = None
        self._view: Any = None
        self._view_for: tuple | None = None
        self._dirty = True
        self.keymap = Keymap.for_app("hearthglyph", "decode-keys.json", name="Decode")
        k = self.keymap
        k.add("Add a step", self.add_step, "ctrl+n", group="Recipe", hint="from the list of operations")
        k.add("Magic: work out the recipe", self.run_magic, "ctrl+g", group="Recipe",
              hint="peel off layers of encoding automatically")
        k.add("Save the recipe", self.save_recipe, "ctrl+s", group="Recipe")
        k.add("Open a saved recipe", self.open_recipe, "ctrl+o", group="Recipe")
        k.add("Copy the recipe as text", self.copy_recipe, "ctrl+t", group="Recipe")
        k.add("Clear the recipe", self.clear_recipe, "ctrl+x", group="Recipe")
        k.add("Copy the output", self.copy_output, "ctrl+y", group="Output")
        k.add("Write the output to a file", self.write_output, "ctrl+w", group="Output")
        k.add("Run again", self.rerun, "ctrl+r", group="Output", hint="needed for very large inputs")
        k.add("Next area", lambda: self._cycle(1), "tab", group="Move")
        k.add("Previous area", lambda: self._cycle(-1), "shift+tab", group="Move")
        k.add("Quit", lambda: self.app.quit(), "ctrl+q", group="Move")
        self._sync_focus()

    # ------------------------------------------------------------ data
    @property
    def data(self) -> bytes:
        """The input, as bytes."""
        if self.binary_input is not None:
            return self.binary_input
        return self.input.text.encode("utf-8")

    def set_input(self, data: "bytes | str") -> None:
        """Replace the input."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        try:
            text = data.decode("utf-8")
            if "\x00" in text:
                raise UnicodeDecodeError("utf-8", data, 0, 1, "NUL")
            self.binary_input = None
            self.input.read_only = False
            self.input.text = text
        except UnicodeDecodeError:
            self.binary_input = bytes(data)
            self.input.read_only = True
            self.input.text = ""
        self._changed()

    def _changed(self) -> None:
        self._dirty = True

    def rerun(self) -> None:
        """Run the recipe now."""
        self.result = self.recipe.run(self.data)
        self._dirty = False
        self.selected = max(0, min(self.selected, len(self.recipe) - 1))

    def _maybe_run(self) -> None:
        if self._dirty and (len(self.data) <= LIVE_LIMIT or self.result is None):
            self.rerun()

    @property
    def shown(self) -> bytes | None:
        """What the output pane shows: the chosen step's output (or the input, with no steps)."""
        if self.result is None:
            return None
        if not self.recipe.steps:
            return self.result.input
        r = self.result.steps[self.selected]
        return r.output

    # ------------------------------------------------------------ recipe actions
    def add_step(self) -> None:
        """Choose an operation to add after the chosen step."""
        cmds = [Command(o.title, (lambda o=o: self._insert(o.id)), o.hint, "", o.group) for o in OPS.values()]
        open_palette(self.app, cmds, placeholder="Add a step…")

    def _insert(self, op_id: str) -> None:
        at = self.selected + 1 if self.recipe.steps else 0
        self.recipe.steps.insert(at, Step(op_id))
        self.selected = at
        self.focus = "recipe"
        self._sync_focus()
        self._changed()
        if OPS[op_id].params and any(v == "" for v in OPS[op_id].params.values()):
            self.edit_step()                   # it needs a setting (XOR's key, say): ask now

    def edit_step(self) -> None:
        """Change the chosen step's settings (typed as ``name=value``)."""
        if not self.recipe.steps:
            return
        step = self.recipe.steps[self.selected]
        o = OPS[step.op]
        if not o.params:
            self.app.toast(f"{o.title} has no settings")
            return
        now = " ".join(f"{k}={v}" for k, v in {**o.params, **step.params}.items())

        def check(text: str) -> None:
            try:
                Recipe.parse(f"{step.op} {text}")
            except (DecodeError, HearthKeyError, ValueError) as e:
                raise ValidationError(getattr(e, "message", str(e))) from e

        def done(text: str) -> None:
            parsed = Recipe.parse(f"{step.op} {text}")
            step.params = {k: v for k, v in parsed.steps[0].params.items() if str(v) != str(o.params[k])}
            self._changed()
        ask_text(self.app, o.title, "Settings, as name=value:", on_submit=done, value=now, validate=check)

    def toggle_step(self) -> None:
        if self.recipe.steps:
            s = self.recipe.steps[self.selected]
            s.enabled = not s.enabled
            self._changed()

    def delete_step(self) -> None:
        if self.recipe.steps:
            del self.recipe.steps[self.selected]
            self.selected = max(0, self.selected - 1)
            self._changed()

    def move_step(self, d: int) -> None:
        i, j = self.selected, self.selected + d
        if self.recipe.steps and 0 <= j < len(self.recipe.steps):
            st = self.recipe.steps
            st[i], st[j] = st[j], st[i]
            self.selected = j
            self._changed()

    def clear_recipe(self) -> None:
        self.recipe = Recipe()
        self.selected = 0
        self.name = ""
        self._changed()

    def run_magic(self) -> None:
        """Work out a recipe for the input and use it."""
        found = magic(self.data)
        if not found.recipe.steps:
            self.app.toast("nothing to peel off: it already reads as well as it will", "warn")
            return
        self.recipe = found.recipe
        self.selected = len(found.recipe) - 1
        self.focus = "recipe"
        self._sync_focus()
        self._changed()
        self.app.toast(f"magic: {found.recipe.text()}", "good", 4)

    def save_recipe(self) -> None:
        if not self.recipe.steps:
            self.app.toast("there are no steps to save", "warn")
            return

        def done(name: str) -> None:
            name = name.strip()
            if name:
                self.book.put(self.recipe, name)
                self.name = name
                self.app.toast(f"saved {name!r}")
        ask_text(self.app, "Save the recipe", "Name:", on_submit=done, value=self.name)

    def open_recipe(self) -> None:
        names = self.book.names()
        if not names:
            self.app.toast("no saved recipes yet (ctrl+s saves one)", "warn")
            return

        def load(n: str) -> None:
            self.recipe = self.book.get(n)
            self.name = n
            self.selected = max(0, len(self.recipe) - 1)
            self._changed()
        open_palette(self.app, [Command(n, (lambda n=n: load(n)), self.book.get(n).text()) for n in names],
                     placeholder="Open a recipe…")

    def copy_recipe(self) -> None:
        text = self.recipe.text()
        self.app.copy(text)
        self.app.toast("recipe copied" if text else "the recipe is empty")

    def copy_output(self) -> None:
        out = self.shown
        if out is None:
            return
        self.app.copy(as_text(out))
        self.app.toast(f"copied {len(out):,} bytes")

    def write_output(self) -> None:
        out = self.shown
        if out is None:
            return

        def done(path) -> None:
            try:
                Path(path).write_bytes(out)
            except OSError as e:
                self.app.toast(f"couldn't write it: {e}", "bad")
                return
            self.app.toast(f"wrote {len(out):,} bytes to {Path(path).name}")
        pick_file(self.app, mode="save", name="output.bin", on_pick=done)

    # ------------------------------------------------------------ input
    def _cycle(self, d: int) -> None:
        order = ["input", "recipe", "output"]
        self.focus = order[(order.index(self.focus) + d) % 3]
        self._sync_focus()

    def _sync_focus(self) -> None:
        self.input.focused = self.focus == "input"
        if self._view is not None:
            self._view.focused = self.focus == "output"

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if self.focus == "input":
            if ev in ("tab", "shift+tab"):
                return False                       # to the keymap
            if ev == "escape":
                self._cycle(1)
                return True
            return self.input.handle(ev)
        if self.focus == "recipe":
            n = len(self.recipe.steps)
            if ev == "up" and n:
                self.selected = max(0, self.selected - 1)
            elif ev == "down" and n:
                self.selected = min(n - 1, self.selected + 1)
            elif ev == "home":
                self.selected = 0
            elif ev == "end":
                self.selected = max(0, n - 1)
            elif ev == "a":
                self.add_step()
            elif ev == "enter":
                self.edit_step()
            elif ev == "space":
                self.toggle_step()
            elif ev in ("delete", "backspace"):
                self.delete_step()
            elif ev == "alt+up":
                self.move_step(-1)
            elif ev == "alt+down":
                self.move_step(1)
            elif ev == "m":
                self.run_magic()
            elif ev in ("q", "escape"):
                self.app.quit()
            else:
                return False
            return True
        if ev == "h":
            self.show_hex = not self.show_hex
            self._view_for = None
            return True
        if ev in ("q", "escape"):
            self.app.quit()
            return True
        return bool(self._view is not None and self._view.handle(ev))

    def update(self, dt: float) -> None:
        self._maybe_run()

    # ------------------------------------------------------------ drawing
    def _output_view(self, out: bytes, width: int) -> Any:
        key = (id(self.result), self.selected, self.show_hex, len(out), width)
        if self._view_for != key:
            text = None
            if not self.show_hex:
                try:
                    text = out.decode("utf-8")
                    if "\x00" in text:
                        text = None
                except UnicodeDecodeError:
                    text = None
            if text is None:
                self._view = HexView(out)
            else:
                lang = None
                try:
                    json.loads(text)
                    lang = "json"
                except ValueError:
                    pass
                room = max(10, width - 1)                    # decoded text is often one long line: wrap it
                lines = []
                for line in text[:2_000_000].split("\n"):
                    lines += [line[i:i + room] for i in range(0, len(line), room)] or [""]
                self._view = CodeView("\n".join(lines), language=lang, line_numbers=False)
            self._view_for = key
            self._sync_focus()
        return self._view

    def draw(self, s: Surface) -> None:
        self._maybe_run()
        th = _theme()
        W, H = s.width, s.height
        title = "Decode" + (f" · {self.name}" if self.name else "")
        in_h = max(4, min(10, H // 4))
        # input
        info = f"{len(self.data):,} bytes"
        box = panel(s, Rect(0, 0, W, in_h), f"Input · {info}", focus=self.focus == "input")
        if self.binary_input is not None:
            d = describe(self.binary_input[:65536])
            box.text(0, 0, truncate(f"binary input ({d.get('file type') or 'no known file type'}, "
                                    f"entropy {d['entropy']}) - shown as hex in the output", box.width), th.muted)
        else:
            self.input.draw(box)
            if not self.data:
                box.text(0, 0, "type or paste here; ctrl+g works out a recipe", th.muted)
        # recipe
        side = min(40, max(26, W // 3))
        rh = H - in_h - 1
        rbox = panel(s, Rect(0, in_h, side, rh), f"{title}", focus=self.focus == "recipe")
        steps = self.result.steps if self.result else []
        if not self.recipe.steps:
            rbox.text(0, 0, truncate("no steps yet", rbox.width), th.muted)
            rbox.text(0, 2, truncate("a  add a step", rbox.width), th.text)
            rbox.text(0, 3, truncate("ctrl+g  magic", rbox.width), th.text)
        y = 0
        top = max(0, self.selected - (rbox.height // 2 - 1)) if self.recipe.steps else 0
        for i, st in enumerate(self.recipe.steps):
            if i < top:
                continue
            if y >= rbox.height:
                break
            res = steps[i] if i < len(steps) else None
            mark, colour = ("·", th.muted) if not st.enabled else \
                (("✓", th.good) if res is not None and res.ok else (("✗", th.bad) if res is not None else ("…", th.muted)))
            sel = i == self.selected
            base = th.highlight if sel and self.focus == "recipe" else (th.highlight_dim if sel else th.text)
            rbox.text(0, y, " " * rbox.width, base)
            rbox.text(0, y, f"{i + 1:>2} ", base)
            rbox.text(3, y, mark, base if sel else colour)
            label = OPS[st.op].title if st.op in OPS else st.op
            rbox.text(5, y, truncate(label, rbox.width - 5), base if st.enabled else th.muted)
            y += 1
            if st.params and y < rbox.height:
                text = " ".join(f"{k}={v}" for k, v in st.params.items())
                rbox.text(5, y, truncate(text, rbox.width - 5), th.muted)
                y += 1
            if res is not None and res.error and y < rbox.height and not (res.error == "an earlier step failed"):
                rbox.text(5, y, truncate(res.error, rbox.width - 5), th.bad)
                y += 1
        # output
        obox_rect = Rect(side, in_h, W - side, rh)
        out = self.shown
        label = "Output"
        if self.recipe.steps and self.result:
            label = f"Output of step {self.selected + 1}"
        if out is not None:
            d = describe(out[:65536])
            facts = [f"{len(out):,} bytes", f"entropy {d['entropy']}"]
            if d.get("file type"):
                facts.append(d["file type"])
            label += " · " + " · ".join(facts)
        obox = panel(s, obox_rect, truncate(label, max(1, W - side - 4)), focus=self.focus == "output")
        if self.result is None and self._dirty:
            obox.text(0, 0, "large input: ctrl+r runs the recipe", th.muted)
        elif out is None:
            err = self.result.steps[self.selected].error if self.result and self.result.steps else None
            obox.text(0, 0, truncate(f"✗ {err}" if err else "nothing yet", obox.width), th.bad if err else th.muted)
        else:
            view = self._output_view(out, obox.width)
            view.draw(obox.sub(0, 0, obox.width, obox.height))
            hint = "h text" if self.show_hex else "h hex"
            if obox.width > 20:
                obox.text(obox.width - display_width(hint), obox.height - 1, hint, th.muted)
        key_hints(s, H - 1, [("tab", "area"), ("a", "add"), ("enter", "settings"), ("ctrl+g", "magic"),
                             ("ctrl+y", "copy"), ("?", "keys"), ("ctrl+q", "quit")])


def run_decode(data: "bytes | str" = b"", recipe: str | None = None, **app_options: Any) -> None:
    """Open the decode screen (and run it until quit)."""
    app = App(DecodeScene(data, recipe), title="decode", **app_options)
    app.keymap.standard()
    app.run()


if __name__ == "__main__":                      # pragma: no cover
    import sys
    run_decode(Path(sys.argv[1]).read_bytes() if len(sys.argv) > 1 and os.path.exists(sys.argv[1]) else b"")
