"""Tools for making games: a developer overlay with the numbers that matter, time controls
(pause, one step at a time, slow motion), and hot reload, so a level or sprite edited in another
window changes in the running game.

::

    from hearthglyph.engine.devtools import DevOverlay, HotReload

    def on_enter(self):
        DevOverlay(world=self.world, camera=self.camera, scene=self).attach(self.app)   # F3, F4
        TimeControls(self).attach(self.app)                     # F5 pause, F6 step, F7/F8 speed, F9
        reload = HotReload().attach(self.app)
        reload.tiles(self.physics.tiles, "level.txt")
        reload.look(self.hero[Animation], "body", "kindle.json")

**F3** shows frames a second, how long a frame takes and how much of the screen it redraws,
the game's logic steps, entities and the time each system takes, the camera, held keys and
anything you :meth:`~DevOverlay.watch`. **F4** outlines every entity's box.

:class:`HotReload` checks files twice a second. A file that fails to load (half saved, or with a
mistake in it) leaves the game as it was and says what went wrong.
"""
from __future__ import annotations

import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthglyphException, HearthValueError, StateError
from ..term.buffer import Surface
from ..term.layout import Rect

PANEL = "on #101418"
TEXT = "#c8d0d8"
DIM = "#7a8490"
GOOD, WARN, BAD = "#7fd07f", "#e0c060", "#e07060"
BOX_STYLE = "#ff5ad0"


class DevOverlay:
    """A panel of numbers over the game, and outlines of entity boxes.

    :param world: the :class:`~hearthglyph.engine.entities.World` to report on (and time)
    :param camera: the :class:`~hearthglyph.engine.camera.Camera` the world is drawn with
    :param scene: a :class:`~hearthglyph.engine.loop.GameScene`, for its logic steps and blending
    :param key: toggles the panel; ``boxes_key`` toggles the outlines
    :param shown: start with the panel showing
    """

    def __init__(self, world: Any = None, camera: Any = None, scene: Any = None, *, key: str = "f3",
                 boxes_key: str = "f4", shown: bool = False):
        self.world, self.camera, self.scene = world, camera, scene
        self.key, self.boxes_key = key, boxes_key
        self.shown = shown
        self.boxes = False
        self.app: Any = None
        self._watches: list[tuple[str, Callable[[], Any]]] = []
        self._frames: deque[float] = deque(maxlen=240)
        self._ticks: deque[tuple[float, int]] = deque(maxlen=240)
        self.clock: Callable[[], float] = time.perf_counter
        if world is not None:
            world.profile = True

    # --------------------------------------------------------------- setting up
    def attach(self, app: Any) -> "DevOverlay":
        """Draw over every scene of ``app``, with the keys to show and hide. Returns itself."""
        if self.app is not None:
            raise StateError("this overlay is already attached", hint="detach() it first")
        self.app = app
        app.overlays.append(self.draw)
        app.global_keys[self.key] = self.toggle
        if self.boxes_key:
            app.global_keys[self.boxes_key] = self.toggle_boxes
        return self

    def detach(self) -> None:
        if self.app is None:
            return
        if self.draw in self.app.overlays:
            self.app.overlays.remove(self.draw)
        for k in (self.key, self.boxes_key):
            self.app.global_keys.pop(k, None)
        self.app = None

    def toggle(self) -> None:
        self.shown = not self.shown

    def toggle_boxes(self) -> None:
        self.boxes = not self.boxes

    def watch(self, label: str, fn: Callable[[], Any]) -> "DevOverlay":
        """Show ``label: fn()`` in the panel every frame (``watch("hero", lambda: hero[Position])``)."""
        if not callable(fn):
            raise HearthValueError(f"watch needs a function, got {fn!r}", value=fn)
        self._watches.append((str(label), fn))
        return self

    # ------------------------------------------------------------------ numbers
    @property
    def fps(self) -> float:
        """Frames drawn a second, over the last second or so."""
        f = self._frames
        if len(f) < 2 or f[-1] <= f[0]:
            return 0.0
        return (len(f) - 1) / (f[-1] - f[0])

    @property
    def steps_per_second(self) -> float:
        """The scene's logic steps a second, measured."""
        t = self._ticks
        if len(t) < 2 or t[-1][0] <= t[0][0]:
            return 0.0
        return (t[-1][1] - t[0][1]) / (t[-1][0] - t[0][0])

    def lines(self) -> list[tuple[str, str]]:
        """What the panel says: ``(text, style)`` lines."""
        out: list[tuple[str, str]] = []
        app = self.app
        fps = self.fps
        target = getattr(app, "fps", 0) or 0
        colour = GOOD if not target or fps >= target * 0.9 else WARN if fps >= target * 0.6 else BAD
        screen = getattr(app, "screen", None)
        cells = getattr(screen, "last_cells", 0)
        size = (screen.front.width * screen.front.height) if screen is not None else 0
        out.append((f"{fps:5.1f} fps · frame {getattr(app, 'frame_ms', 0.0):5.1f} ms", colour))
        if screen is not None:
            share = 100 * cells / size if size else 0
            out.append((f"redrew {cells} cells ({share:.0f}%) · {screen.last_bytes / 1024:.1f} KiB", TEXT))
        scene = self.scene
        loop = getattr(scene, "loop", None)
        if loop is not None:
            sps = self.steps_per_second
            paused = " · paused" if getattr(scene, "paused", False) else ""
            scale = getattr(scene, "time_scale", 1.0)
            speed = f" · ×{scale:g}" if scale != 1.0 else ""
            want = loop.rate * scale
            out.append((f"logic {sps:5.1f}/{want:g} a second · tick {loop.tick}{speed}{paused}",
                        GOOD if not sps or sps >= want * 0.95 else WARN))
            if loop.dropped:
                out.append((f"dropped {loop.dropped:.2f} s of slow frames", WARN))
        world = self.world
        if world is not None:
            total = sum(world.timings.values())
            out.append((f"{len(world)} entities · step {total:.2f} ms", TEXT))
            for name, ms in sorted(world.timings.items(), key=lambda kv: -kv[1])[:5]:
                out.append((f"  {name:<12} {ms:6.2f} ms", DIM))
        cam = self.camera
        if cam is not None:
            pan = " · panning" if cam.panning else ""
            out.append((f"camera {cam.x:.1f}, {cam.y:.1f}{pan}", TEXT))
        held = getattr(app, "held", None)
        if held is not None:
            keys = ", ".join(sorted(held.held)) or "none"
            how = "releases" if held.releases else "timed"
            out.append((f"keys ({how}) {keys}"[:60], DIM))
        for label, fn in self._watches:
            try:
                value = fn()
            except Exception as e:                       # a watch must never break the game
                value = f"<{type(e).__name__}: {e}>"
            out.append((f"{label}: {value}"[:60], TEXT))
        return out

    # ------------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        """Note the frame, and draw the panel and boxes if they're showing."""
        now = self.clock()
        self._frames.append(now)
        while len(self._frames) > 2 and now - self._frames[0] > 1.0:
            self._frames.popleft()
        loop = getattr(self.scene, "loop", None)
        if loop is not None:
            self._ticks.append((now, loop.tick))
            while len(self._ticks) > 2 and now - self._ticks[0][0] > 1.0:
                self._ticks.popleft()
        if self.boxes and self.world is not None:
            self._draw_boxes(s)
        if self.shown:
            self._draw_panel(s)

    def _draw_panel(self, s: Surface) -> None:
        lines = self.lines()
        w = min(s.width, max(len(t) for t, _ in lines) + 2)
        h = min(s.height, len(lines))
        r = Rect(s.width - w, 0, w, h)
        s.fill(" ", PANEL, r)
        for i, (text, style) in enumerate(lines[:h]):
            s.text(r.x + 1, r.y + i, text[: w - 2], f"{style} {PANEL}")

    def _draw_boxes(self, s: Surface) -> None:
        alpha = getattr(self.scene, "alpha", 1.0) if self.scene is not None else 1.0
        origin = self.camera.origin(alpha) if self.camera is not None else (0, 0)
        world = self.world
        from .entities import Position
        for e, pos in world.query(Position):
            box = world.box_of(e)
            if box is None:
                continue
            x, y = pos.at(alpha)                     # blended like the sprites
            left = box[0] - pos.x + x - origin[0]
            top = box[1] - pos.y + y - origin[1]
            draw_box(s, round(left), round(top), max(1, round(box[2])), max(1, round(box[3])))


def draw_box(s: Surface, x: int, y: int, w: int, h: int, style: str = BOX_STYLE) -> None:
    """Outline a box of cells with dashes (or tint it, when it's too thin to outline)."""
    if x + w <= 0 or y + h <= 0 or x >= s.width or y >= s.height:
        return
    if w < 2 or h < 2:
        s.recolor(f"on {style}", Rect(x, y, w, h))
        return
    right, bottom = x + w - 1, y + h - 1
    s.text(x, y, "┌" + "┄" * (w - 2) + "┐", style)
    s.text(x, bottom, "└" + "┄" * (w - 2) + "┘", style)
    for yy in range(y + 1, bottom):
        s.text(x, yy, "┆", style)
        s.text(right, yy, "┆", style)


#: Speeds the time controls step through.
SPEEDS = (1 / 16, 1 / 8, 1 / 4, 1 / 2, 1.0, 2.0, 4.0)


class TimeControls:
    """Pause, step one frame, slow motion and fast forward for a
    :class:`~hearthglyph.engine.loop.GameScene`, on keys, with a note in the corner of the screen
    while time isn't running normally. For tuning: frame data in a fighter, a jump's arc, a boss's
    pattern.

    Keys (``None`` leaves one out): ``pause`` (F5) pauses and resumes, ``step`` (F6) runs one step
    (pausing first), ``slower`` (F7) and ``faster`` (F8) go through :data:`SPEEDS`, ``normal`` (F9)
    goes back to full speed. On a Mac the F-keys usually need fn held.
    """

    def __init__(self, scene: Any, *, pause: str | None = "f5", step: str | None = "f6",
                 slower: str | None = "f7", faster: str | None = "f8", normal: str | None = "f9",
                 speeds: tuple[float, ...] = SPEEDS):
        if not speeds or 1.0 not in speeds or sorted(speeds) != list(speeds):
            raise HearthValueError("speeds must be in order and include 1.0", value=speeds)
        self.scene = scene
        self.speeds = tuple(float(s) for s in speeds)
        self.keys = {"pause": pause, "step": step, "slower": slower, "faster": faster, "normal": normal}
        self.app: Any = None
        self.stepped = 0                        # steps taken one at a time

    def attach(self, app: Any) -> "TimeControls":
        if self.app is not None:
            raise StateError("these time controls are already attached", hint="detach() them first")
        self.app = app
        actions = {"pause": self.toggle, "step": self.step, "slower": self.slower, "faster": self.faster,
                   "normal": self.normal}
        for what, key in self.keys.items():
            if key:
                app.global_keys[key] = actions[what]
        app.overlays.append(self.draw)
        return self

    def detach(self) -> None:
        if self.app is None:
            return
        for key in self.keys.values():
            if key:
                self.app.global_keys.pop(key, None)
        if self.draw in self.app.overlays:
            self.app.overlays.remove(self.draw)
        self.app = None

    def toggle(self) -> None:
        """Pause, or carry on."""
        self.scene.paused = not self.scene.paused

    def step(self, steps: int = 1) -> None:
        """Run ``steps`` steps, pausing first if running."""
        self.scene.paused = True
        for _ in range(steps):
            self.scene.step_once()
            self.stepped += 1

    def _move(self, by: int) -> None:
        now = self.scene.time_scale
        i = min(range(len(self.speeds)), key=lambda k: abs(self.speeds[k] - now))
        self.scene.time_scale = self.speeds[max(0, min(len(self.speeds) - 1, i + by))]

    def slower(self) -> None:
        self._move(-1)

    def faster(self) -> None:
        self._move(1)

    def normal(self) -> None:
        """Full speed, not paused."""
        self.scene.time_scale = 1.0
        self.scene.paused = False

    @property
    def label(self) -> str:
        """What the corner says: empty while time runs normally."""
        scene = self.scene
        scale = scene.time_scale
        speed = "" if scale == 1.0 else (f"×1/{round(1 / scale)}" if scale < 1 else f"×{scale:g}")
        if scene.paused:
            return f"⏸ paused · tick {scene.tick}" + (f" · {speed}" if speed else "")
        return f"▶ {speed}" if speed else ""

    def draw(self, s: Surface) -> None:
        text = self.label
        if text:
            s.text(0, 0, f" {text} ", f"bold #101418 on {WARN}")


class HotReload:
    """Watches files and calls a function when one changes (checked every ``interval`` seconds
    once :meth:`attach`\\ ed to an app, or whenever you call :meth:`check`).

    A function that raises leaves things as they were: the error is kept in :attr:`errors`, shown
    as a toast when attached, and the file is tried again when it next changes.
    """

    def __init__(self, interval: float = 0.5):
        if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not 0.05 <= interval <= 60:
            raise HearthValueError(f"interval must be seconds from 0.05 to 60, got {interval!r}", value=interval)
        self.interval = float(interval)
        self.app: Any = None
        self.errors: list[tuple[Path, BaseException]] = []
        self.reloads = 0
        self._files: dict[Path, list[Callable[[Path], Any]]] = {}
        self._seen: dict[Path, tuple[int, int] | None] = {}
        self._timer: Any = None

    @staticmethod
    def _stamp(path: Path) -> tuple[int, int] | None:
        try:
            st = path.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def watch(self, path: Any, on_change: Callable[[Path], Any]) -> Path:
        """Call ``on_change(path)`` whenever the file changes. Returns the path."""
        if not callable(on_change):
            raise HearthValueError(f"on_change must be a function, got {on_change!r}", value=on_change)
        p = Path(path)
        self._files.setdefault(p, []).append(on_change)
        self._seen.setdefault(p, self._stamp(p))
        return p

    def unwatch(self, path: Any) -> None:
        p = Path(path)
        self._files.pop(p, None)
        self._seen.pop(p, None)

    @property
    def files(self) -> list[Path]:
        return list(self._files)

    def check(self) -> list[Path]:
        """Look at every file; reload those that changed. Returns them.

        A file that's missing for a moment (an editor saving by replacing it) waits until it's
        back."""
        changed = []
        for p, fns in list(self._files.items()):
            stamp = self._stamp(p)
            if stamp is None or stamp == self._seen.get(p):
                continue
            self._seen[p] = stamp
            changed.append(p)
            for fn in fns:
                try:
                    fn(p)
                except Exception as e:                    # keep the game going whatever the file says
                    self.errors.append((p, e))
                    del self.errors[:-20]
                    self._say(f"couldn't reload {p.name}: {_brief(e)}", "error")
                    break
            else:
                self.reloads += 1
                self._say(f"reloaded {p.name}", "info")
        return changed

    def _say(self, text: str, style: str) -> None:
        if self.app is not None:
            self.app.toast(text, style)

    def attach(self, app: Any) -> "HotReload":
        """Check every ``interval`` seconds on ``app``'s clock, with toasts. Returns itself."""
        if self._timer is not None:
            raise StateError("already attached", hint="detach() it first")
        self.app = app
        self._timer = app.every(self.interval, self.check)
        return self

    def detach(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = None
        self.app = None

    # ------------------------------------------------------------------ helpers
    def tiles(self, tiles: Any, path: Any) -> Any:
        """Keep ``tiles`` (a :class:`~hearthglyph.engine.physics.Tiles`) in step with a level file
        (plain rows, or JSON with ``rows`` and a ``legend``). Returns the tiles."""
        def load(p: Path) -> None:
            rows, legend = type(tiles).read(p)
            tiles.replace(rows, legend)
        self.watch(path, load)
        return tiles

    def look(self, animation: Any, name: str, path: Any, dx: int | None = None, dy: int | None = None) -> Any:
        """Keep the layer ``name`` of an :class:`~hearthglyph.engine.animation.Animation` in step
        with a sprite file (the sprite editor's format). Returns the animation."""
        from .animation import load_look

        def load(p: Path) -> None:
            old = animation.layer(name)
            ox = old.dx if old is not None and dx is None else (dx or 0)
            oy = old.dy if old is not None and dy is None else (dy or 0)
            animation.equip(load_look(p, name=name, dx=ox, dy=oy))
        self.watch(path, load)
        return animation

    def __repr__(self) -> str:
        return f"HotReload({len(self._files)} files, {self.reloads} reloads, {len(self.errors)} errors)"


def _brief(e: BaseException) -> str:
    if isinstance(e, HearthglyphException):
        text = e.message if hasattr(e, "message") else str(e)
        subs = getattr(e, "exceptions", None)
        if subs:
            text += ": " + "; ".join(getattr(x, "message", str(x)) for x in subs[:2])
        return text[:80]
    return f"{type(e).__name__}: {e}"[:80]
