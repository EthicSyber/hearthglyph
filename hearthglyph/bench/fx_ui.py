"""The ``hearthglyph fx`` playground: try every particle and effect of :mod:`hearthglyph.term.fx`
on a little stage, change them, and copy the Python that makes them.

On the left, the effects and particle presets (``↑``/``↓``); ``enter`` or ``space`` plays one
(an effect runs again; particles start, or stop if they're running). ``c`` changes its colour,
``-``/``+`` its size or strength, ``a`` plays effects over and over, ``l`` turns the stage's
lighting on or off (effects light their surroundings), ``m`` turns reduced motion on or off,
``y`` copies the Python for the selected one, ``x`` clears the stage and ``q`` quits.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

from ..term import App, Scene, key_hints, panel
from ..term.buffer import Surface
from ..term.color import Style
from ..term.fx import (FX, PRESETS, Aura, Beam, Entrance, Explosion, Lightning, Portal, Projectile, Rays, Shockwave,
                       Slash, emitter)
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.light import LightMap
from ..term.motion import Shake, reduce_motion, set_reduce_motion
from ..term.pixels import PixelCanvas
from ..term.theme import current as _theme
from ..term.width import truncate

__all__ = ["FXScene", "ITEMS", "Item", "run_fx"]

COLOURS = ["#ffd24a", "#ff3a5a", "#5ad0ff", "#7cf07a", "#c88aff", "#ff8c42", "#ffffff"]
FLOOR = ("#2e2620", "#28211c")
SKY = "#15110e"


@dataclass
class Item:
    """One thing to try: ``make(w, h, colour, size)`` returns ``(class name, keyword
    arguments)`` for a stage ``w``×``h`` pixels."""
    name: str
    kind: str                                      # "effect" or "particles"
    make: Callable[[int, int, str, float], tuple[str, dict[str, Any]]]
    colour: str | None = None
    note: str = ""
    sizes: tuple[float, ...] = (0.6, 1.0, 1.5, 2.2)
    size: int = 1
    extra: dict[str, Any] = field(default_factory=dict)


def _r(v: float) -> int:
    return int(round(v))


def _pt(x: float, y: float) -> tuple[int, int]:
    return _r(x), _r(y)


ITEMS: list[Item] = [
    Item("Lightning", "effect", lambda w, h, c, k: ("Lightning", dict(
        start=_pt(w * 0.45, 0), end=_pt(w * 0.66, h * 0.6), color=c, branches=_r(3 * k)))),
    Item("Chain lightning", "effect", lambda w, h, c, k: ("Lightning", dict(
        start=_pt(w * 0.12, h * 0.55), end=_pt(w * 0.4, h * 0.62), color=c, branches=1, duration=0.9,
        chain=(_pt(w * 0.66, h * 0.6), _pt(w * 0.9, h * 0.64))))),
    Item("Laser", "effect", lambda w, h, c, k: ("Beam", dict(
        start=_pt(w * 0.16, h * 0.56), end=_pt(w * 0.64, h * 0.56), color=c, width=max(1, _r(3 * k)))),
        colour="#ff3a5a"),
    Item("Sweeping laser", "effect", lambda w, h, c, k: ("Beam", dict(
        start=_pt(w * 0.16, h * 0.4), end=_pt(w * 0.45, h * 0.78), color=c, width=max(1, _r(2 * k)), hold=1.0,
        sweep_to=_pt(w * 0.95, h * 0.78))), colour="#5ad0ff"),
    Item("Slash", "effect", lambda w, h, c, k: ("Slash", dict(
        x=_r(w * 0.66), y=_r(h * 0.6), angle=-35, length=_r(20 * k), color=c, width=max(1, _r(2 * k)))),
        colour="#ffffff"),
    Item("Fireball", "effect", lambda w, h, c, k: ("Projectile", dict(
        start=_pt(w * 0.2, h * 0.55), end=_pt(w * 0.66, h * 0.6), color=c, duration=0.6, size=round(2 * k, 1),
        particles="fire", arc=10)), colour="#ff9a3a"),
    Item("Explosion", "effect", lambda w, h, c, k: ("Explosion", dict(x=_r(w * 0.66), y=_r(h * 0.6),
                                                                     radius=_r(12 * k)))),
    Item("Shockwave", "effect", lambda w, h, c, k: ("Shockwave", dict(
        x=_r(w * 0.66), y=_r(h * 0.76), radius=_r(w * 0.4 * k), color=c, squash=0.35)), colour="#ffe8b0"),
    Item("Aura", "effect", lambda w, h, c, k: ("Aura", dict(x=_r(w * 0.66), y=_r(h * 0.6), radius=_r(13 * k),
                                                           color=c, duration=3.0))),
    Item("Portal", "effect", lambda w, h, c, k: ("Portal", dict(x=_r(w * 0.4), y=_r(h * 0.55), rx=_r(9 * k),
                                                               ry=_r(15 * k), color=c)), colour="#c88aff"),
    Item("Light rays", "effect", lambda w, h, c, k: ("Rays", dict(
        x=_r(w * 0.42), y=-2, angle=78, spread=_r(26 * k), length=h + 10, count=5, color=c, duration=3.0)),
        colour="#fff2c0"),
    Item("Dramatic entrance", "effect", lambda w, h, c, k: ("Entrance", dict(
        x=_r(w * 0.66), y=_r(h * 0.6), width=w, height=h, title="THE FOREMAN",
        subtitle="Slag Golem · Ember Mine", color=c)), colour="#ffd890"),
]

SKY_WIDE = ("rain", "snow", "leaves")             # fall from the top, across the whole stage


def _particles(name: str) -> Callable[[int, int, str | None, float], tuple[str, dict[str, Any]]]:
    preset = PRESETS[name]

    def make(w: int, h: int, colour: str | None, k: float) -> tuple[str, dict[str, Any]]:
        wide = name in SKY_WIDE
        kw: dict[str, Any] = {"name": name, "x": _r(w * (0.5 if wide else 0.66)), "y": -2 if wide else _r(h * 0.62)}
        if preset["rate"]:
            kw["rate"] = round(preset["rate"] * k, 1)
        else:
            kw["burst"] = _r(preset.get("burst", 30) * k)
        if colour:
            kw["colors"] = (colour, preset["colors"][-1])
        return "emitter", kw
    return make


ITEMS += [Item(name.capitalize(), "particles", _particles(name), note="" if PRESETS[name]["rate"] else "burst")
          for name in PRESETS]

CLASSES = {"Lightning": Lightning, "Beam": Beam, "Explosion": Explosion, "Shockwave": Shockwave, "Aura": Aura,
           "Portal": Portal, "Rays": Rays, "Entrance": Entrance, "Slash": Slash, "Projectile": Projectile}


def build(item: Item, w: int, h: int) -> tuple[Any, str]:
    """The effect or emitter for ``item`` on a ``w``×``h`` stage, and the Python that makes it."""
    colour = item.colour if item.colour is not None else (COLOURS[0] if item.kind == "effect" else None)
    if item.name == "Explosion":
        colour = None
    cls, kw = item.make(w, h, colour, item.sizes[item.size])
    if cls == "emitter":
        args = dict(kw)
        name = args.pop("name")
        obj = emitter(name, seed=7, **args)
        code = f"fx.add(emitter({name!r}, " + ", ".join(f"{k}={v!r}" for k, v in args.items()) + "))"
        return obj, code
    obj = CLASSES[cls](**kw)
    code = f"fx.add({cls}(" + ", ".join(f"{k}={v!r}" for k, v in kw.items()) + "))"
    return obj, code


class FXScene(Scene):
    """The effects playground."""
    animated = True

    def __init__(self):
        self.index = 0
        self.fx = FX()
        self.running: dict[str, Any] = {}          # particles left running, by item name
        self.last: tuple[Item, Any] | None = None
        self.repeat = False
        self.lit = True
        self.shake = Shake(max_x=2, max_y=1)
        self.clock = 0.0
        self.stage = (100, 50)
        self._lightmap: LightMap | None = None

    @property
    def item(self) -> Item:
        return ITEMS[self.index]

    # -------------------------------------------------------------- actions
    def play(self) -> None:
        """Play the selected item (particles: start, or stop if running)."""
        it = self.item
        if it.kind == "particles" and it.name in self.running:
            self.running.pop(it.name).stop()
            return
        obj, _ = build(it, *self.stage)
        self.fx.add(obj)
        if it.kind == "particles":
            if obj.running:
                self.running[it.name] = obj
        else:
            self.last = (it, obj)

    def code(self) -> str:
        """The Python for the selected item, as it's set now."""
        return build(self.item, *self.stage)[1]

    def copy(self) -> None:
        self.app.copy(self.code())
        self.app.toast("Copied the Python", "good", 2)

    def recolour(self) -> None:
        it = self.item
        if it.name == "Explosion":
            self.app.toast("An explosion has its own fiery colours", "info", 2)
            return
        options = COLOURS if it.kind == "effect" else [None] + COLOURS
        cur = options.index(it.colour) if it.colour in options else 0
        it.colour = options[(cur + 1) % len(options)]
        self._restart_running(it)

    def resize(self, step: int) -> None:
        it = self.item
        it.size = max(0, min(len(it.sizes) - 1, it.size + step))
        self._restart_running(it)

    def _restart_running(self, it: Item) -> None:
        if it.name in self.running:
            self.running.pop(it.name).stop()
            self.play()

    def clear(self) -> None:
        self.fx.clear()
        self.running.clear()
        self.last = None

    # -------------------------------------------------------------- loop
    def update(self, dt: float) -> None:
        self.clock += dt
        self.fx.update(dt)
        self.shake.add(self.fx.take_trauma())
        self.shake.update(dt)
        self.running = {k: v for k, v in self.running.items() if not v.done}
        if self.repeat and self.last is not None and self.last[1].done:
            it = self.last[0]
            obj, _ = build(it, *self.stage)
            self.fx.add(obj)
            self.last = (it, obj)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action == "press" and ev.button == "left":
            row = ev.y - 2
            if 0 <= ev.x < 26 and 0 <= row < len(ITEMS):
                self.index = row
                self.play()
                return True
            return False
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "k"):
            self.index = (self.index - 1) % len(ITEMS)
        elif ev in ("down", "j"):
            self.index = (self.index + 1) % len(ITEMS)
        elif ev in ("enter", "space"):
            self.play()
        elif ev == "c":
            self.recolour()
        elif ev in ("+", "="):
            self.resize(1)
        elif ev in ("-", "_"):
            self.resize(-1)
        elif ev == "a":
            self.repeat = not self.repeat
            self.app.toast("Playing effects over and over" if self.repeat else "Playing once", "info", 2)
        elif ev == "l":
            self.lit = not self.lit
        elif ev == "m":
            set_reduce_motion(not reduce_motion())
            self.app.toast("Reduced motion on" if reduce_motion() else "Reduced motion off", "info", 2)
        elif ev == "y":
            self.copy()
        elif ev == "x":
            self.clear()
        elif ev in ("q", "escape"):
            self.app.pop(self) if len(self.app.stack) > 1 else self.app.quit()
        else:
            return False
        return True

    # -------------------------------------------------------------- drawing
    def _scene(self, w: int, h: int) -> PixelCanvas:
        from ..realm import art
        c = PixelCanvas(w, h, SKY)
        ground = int(h * 0.74)
        for y in range(ground, h):
            for x in range(w):
                c.set(x, y, FLOOR[(x // 4 + y // 4) % 2])
        for name, fx_ in (("kindle", 0.16), ("golem", 0.66)):
            rows = art.frame(name, self.clock)
            pal = art.palette(name)
            c.blit(int(w * fx_) - len(rows[0]) // 2, ground - len(rows) + 1, rows, pal)
        return c

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        left = Rect(0, 0, 28, H - 1)
        inner = panel(s, left, "Effects", focus=True)
        for i, it in enumerate(ITEMS[: inner.height]):
            here = i == self.index
            mark = "●" if it.name in self.running else " "
            label = f"{mark} {it.name}" + (f" ({it.note})" if it.note else "")
            st = th.highlight if here else (th.accent if it.kind == "effect" else th.text)
            inner.text(0, i, truncate(label, inner.width).ljust(inner.width) if here else truncate(label, inner.width), st)
        right = Rect(28, 0, W - 28, H - 1)
        box = panel(s, right, f"fx · {self.item.name}", focus=False)
        sw, sh = box.width, max(4, (box.height - 3) * 2)
        self.stage = (sw, sh)
        canvas = self._scene(sw, sh)
        if self.lit:
            cell = 4
            lm = LightMap(math.ceil(sw / cell), math.ceil(sh / cell), ambient=0.45)
            self.fx.light(lm, cell=cell, t=self.clock)
            lm.shade(canvas, cell=cell, emissive=frozenset({"#fff0b0", "#ffcf5a", "#ff8c42"}))
        self.fx.draw(canvas)
        self.fx.flash_canvas(canvas)
        dx, dy = self.shake.offset()
        canvas.draw(box.sub(dx, dy, sw, sh // 2))
        entrance = next((x for x in self.fx.items if isinstance(x, Entrance)), None)
        if entrance is not None and entrance.title_shown() > 0:
            k = entrance.title_shown()
            title = entrance.title[: max(0, int(len(entrance.title) * min(1.0, k * 1.5)))]
            box.text(max(0, (sw - len(entrance.title)) // 2), 1, title, Style.parse("bold #ffd890"))
            if k > 0.6:
                box.text(max(0, (sw - len(entrance.subtitle)) // 2), 2, entrance.subtitle, Style.parse("#c8b090"))
        code = self.code()
        box.text(0, box.height - 2, truncate(code, sw), th.muted)
        flags = [("lit" if self.lit else "unlit"), ("repeat" if self.repeat else "once"),
                 ("reduced motion" if reduce_motion() else "full motion"),
                 f"size {self.item.sizes[self.item.size]:g}"]
        box.text(0, box.height - 1, truncate(" · ".join(flags), sw), th.muted)
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "play"), ("c", "colour"), ("+-", "size"), ("a", "repeat"),
                             ("l", "light"), ("m", "motion"), ("y", "copy"), ("x", "clear"), ("q", "quit")], 1)


def run_fx(**app_options: Any) -> None:
    """Open the effects playground in the terminal."""
    App(FXScene(), title="hearthglyph fx", **app_options).run()
