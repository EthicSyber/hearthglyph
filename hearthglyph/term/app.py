"""Scene-stack application loop.

A :class:`Scene` handles events, updates on a fixed tick and draws a frame. The
:class:`App` owns the terminal session, the screen and a stack of scenes; push a
scene to open it, pop to go back. Non-opaque scenes (dialogs) draw on top of the
scene below them.

Apps also run *headless* (no terminal at all) for tests and tooling::

    app = App(MyScene(), headless=(80, 24))
    app.feed("down", "down", "enter")
    app.step()
    print(app.snapshot())
"""
from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from typing import Any, Callable, Sequence

from ..errors import HearthglyphException, HearthTypeError, HearthValueError, RenderError, SceneError, StateError

from .theme import current as _current_theme, set_theme as _set_theme
from .buffer import Screen, Surface
from .words import translated
from .held import HeldKeys
from .keys import Event, Key, KeyboardMode, KeyRelease, Mouse, Resize
from .layout import Rect
from .markup import length as mlen
from .terminal import Terminal
from .widgets import Menu, MenuItem, Toast, panel
from .widgets.basic import wrap_plain

_BACKGROUND_LOCK = threading.Lock()


class Scene:
    """One screen of an app: handles events, updates on a fixed tick and draws a frame.

    Subclass it and override what you need. Set ``opaque = False`` for dialogs that
    draw over the scene below, and ``animated = True`` to redraw every tick."""
    opaque = True      # False: the scene below is drawn first (dialogs, overlays)
    animated = False   # True: redraw every tick even without input
    app_keys = True    # False: app.keymap's actions don't run while this scene is on top (dialogs)
    key_releases = False   # True: ask the terminal for key releases; handle() gets KeyRelease events
    mouse_moves = False    # True: ask for every mouse move, not only drags (hover and tooltips)
    key_latch: "float | None" = None   # without key releases: the longest an interrupted key stays held
    post: "Sequence[Any]" = ()  # post-processing passes (hearthglyph.term.post) run over this scene once drawn
    theme: "str | Any" = None   # the theme it draws in (a name or Theme); None: the one below's, or the current
    app: "App"

    def on_enter(self) -> None:
        """Called when the scene is pushed onto the stack."""

    def on_exit(self) -> None:
        """Called when the scene is popped or replaced."""

    def on_resume(self) -> None:
        """Called when a scene above this one was popped."""

    def handle(self, event: Event) -> bool | None:
        """Handle an input event. Return True if it was used."""
        return False

    def update(self, dt: float) -> None:
        """Advance time by ``dt`` seconds (called every tick)."""

    def draw(self, s: Surface) -> None:
        """Draw the scene onto the full-screen surface ``s``."""


ERROR_POLICIES = ("raise", "dialog", "log")
RECORD_ENV = "HEARTHGLYPH_RECORD"   # a live App records to this file when it is set


def system_copy(text: str) -> bool:
    """Put ``text`` on a Mac's clipboard with ``pbcopy`` (False elsewhere, over SSH, or when
    it fails). :meth:`App.copy` calls this as well as sending OSC 52."""
    if sys.platform != "darwin" or os.environ.get("SSH_TTY") or os.environ.get("SSH_CONNECTION"):
        return False
    exe = shutil.which("pbcopy")
    if exe is None:
        return False
    env = dict(os.environ, LANG="en_US.UTF-8", LC_CTYPE="UTF-8")   # or pbcopy mangles non-ASCII
    try:
        done = subprocess.run([exe], input=str(text).encode("utf-8"), env=env, timeout=2,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


class App:
    """Owns the terminal session, the screen and the scene stack.

    :param root: first scene
    :param fps: update/redraw rate for animated scenes (1-240)
    :param mouse: ``True``/``"drag"`` (clicks, the wheel, and moves while a button is held, so
        dividers, sliders and painting can be dragged), ``"click"`` (no drags), ``"all"`` (every
        move, for hover) or ``False``
    :param headless: ``(width, height)`` to run without a terminal (tests, tooling)
    :param on_error: what to do when a scene raises -

        * ``"raise"`` (default): restore the terminal, then raise :class:`SceneError`
          wrapping the original
        * ``"dialog"``: show the error in a dialog and keep running (the failing
          scene is closed if it failed while drawing)
        * ``"log"``: write it to the log file and keep running
    :param log_file: path for a debug log (stdout belongs to the screen)
    :param debug: enable the F12 debug overlay
    :param key_releases: ask the terminal for key repeats and releases from the start (a scene
        with ``key_releases = True`` asks when it opens). ``app.held`` knows which keys are
        held either way; see :mod:`hearthglyph.term.held`.
    """

    def __init__(self, root: Scene | None = None, *, term: Terminal | None = None, fps: int = 30,
                 mouse: "bool | str" = True, title: str | None = None,
                 headless: tuple[int, int] | None = None, theme: str | None = None,
                 on_error: str = "raise", log_file: str | None = None, debug: bool = False,
                 key_releases: bool = False):
        if not isinstance(fps, int) or isinstance(fps, bool) or not 1 <= fps <= 240:
            raise HearthValueError(f"fps must be an int from 1 to 240, got {fps!r}", value=fps)
        if on_error not in ERROR_POLICIES:
            raise HearthValueError(f"on_error must be one of {ERROR_POLICIES}, got {on_error!r}", value=on_error)
        if mouse not in (True, False, None, "click", "drag", "all"):
            raise HearthValueError(f"bad mouse mode {mouse!r}", hint="True, False, 'click', 'drag' or 'all'")
        if headless is not None and (len(headless) != 2 or min(headless) < 1):
            raise HearthValueError(f"headless size must be (width, height) >= 1, got {headless!r}")
        if theme:
            _set_theme(theme)
        self.headless = headless is not None
        if self.headless:
            term = Terminal(stream=io.StringIO(), infile=io.StringIO(), size=headless, depth=1 << 24)
        self.term = term or Terminal()
        self._closers: list[Callable[[], Any]] = []
        self.clipboard = ""
        from .keymap import Keymap
        self.keymap = Keymap(name="App")      # actions that work in every scene; see keymap.py
        self.keymap._app_ref = self
        self._speed = 1.0
        self.key_releases = bool(key_releases)
        self.held = HeldKeys()             # which keys are down; see term/held.py
        self.fps = fps
        self.mouse = mouse
        self.title = title
        self.on_error = on_error
        self.debug = debug
        self.show_debug = False
        self.stack: list[Scene] = []
        self.running = headless is not None   # headless apps "run" from the start; quit() clears it
        self.dirty = True
        self.screen: Screen | None = Screen(self.term) if self.headless else None
        self.toasts: list[Toast] = []
        self.time = 0.0
        self.errors: list[SceneError] = []
        self.global_keys: dict[str, Callable[[], None]] = {}
        self.overlays: list[Callable[[Surface], Any]] = []   # drawn over every scene (developer tools)
        self.post: list[Any] = []          # post-processing passes over the whole frame (hearthglyph.term.post)
        self._last_event: Event | None = None
        self._frame_ms = 0.0
        self._logger = _make_logger(log_file)
        self.recorder = None
        self._background = None
        if not self.headless and os.environ.get(RECORD_ENV):
            self.record(os.environ[RECORD_ENV])           # set by ``hearthglyph --record`` for scripts
        if root is not None:
            self.push(root)

    # ---------------------------------------------------------------- stack
    @property
    def scene(self) -> Scene | None:
        """The scene on top of the stack (or None)."""
        return self.stack[-1] if self.stack else None

    def push(self, scene: Scene, transition: str | None = None, duration: float = 0.4) -> Scene:
        """Open a scene on top of the stack and return it.

        :param transition: animate the change (``"fade"``, ``"dissolve"``, ``"wipe"``,
            ``"slide_left"``…; see :func:`hearthglyph.term.anim.transition`)
        """
        if transition is not None:
            from .anim import transition as _transition
            _transition(self, scene, transition, duration)
            return scene
        if not isinstance(scene, Scene):
            raise HearthTypeError(f"push() needs a Scene, got {type(scene).__name__}", value=scene)
        scene.app = self
        self.stack.append(scene)
        self._ask_releases(scene)
        self._guard(scene, "on_enter", scene.on_enter)
        self.dirty = True
        return scene

    def _ask_releases(self, scene: Scene) -> None:
        if self.headless or not self.term.in_session:
            return
        if scene.key_releases:
            self.term.enable_key_releases()
        if getattr(scene, "mouse_moves", False):
            self.term.enable_mouse_moves()

    def pop(self, scene: Scene | None = None) -> None:
        """Close the top scene (or ``scene`` and everything above it). Popping twice is harmless."""
        if not self.stack:
            return
        if scene is not None and scene not in self.stack:
            return  # already closed: popping twice is harmless
        if scene is not None:
            while self.stack and self.stack[-1] is not scene:
                top = self.stack.pop()
                self._guard(top, "on_exit", top.on_exit)
        if self.stack:
            top = self.stack.pop()
            self._guard(top, "on_exit", top.on_exit)
        if self.stack:
            self._guard(self.stack[-1], "on_resume", self.stack[-1].on_resume)
        else:
            self.running = False
        self.dirty = True

    def replace(self, scene: Scene, transition: str | None = None, duration: float = 0.4) -> Scene:
        """Swap the top scene for ``scene`` (optionally with an animated ``transition``)."""
        if transition is not None:
            from .anim import transition as _transition
            _transition(self, scene, transition, duration, replace=True)
            return scene
        if self.stack:
            top = self.stack.pop()
            self._guard(top, "on_exit", top.on_exit)
        return self.push(scene)

    def quit(self) -> None:
        """Stop the run loop after the current tick."""
        self.running = False

    def toast(self, text: str, style: str = "info", ttl: float = 2.5) -> None:
        """Show a short notification in the top-right corner. ``style`` is a theme slot name."""
        self.toasts.append(Toast(translated(str(text)), max(0.1, float(ttl)), style))
        self.dirty = True

    def copy(self, text: str) -> bool:
        """Put ``text`` on the clipboard and keep it in :attr:`clipboard`.

        It's sent to the terminal as an OSC 52 request, which works over SSH too. Most modern
        terminals (iTerm2, kitty, WezTerm, Windows Terminal, foot, Alacritty) accept it; some
        need it switched on, tmux needs ``set -g set-clipboard on``, and macOS Terminal ignores
        it, so on a Mac (not over SSH) the text also goes through ``pbcopy``. Returns False when
        nothing was sent (headless, or over 75 KB for OSC 52 with no ``pbcopy`` to fall back on).
        """
        self.clipboard = str(text)
        if self.headless:
            return False
        local = system_copy(self.clipboard)
        data = base64.b64encode(self.clipboard.encode("utf-8")).decode("ascii")
        if len(data) > 100_000:
            return local
        seq = f"\x1b]52;c;{data}\x07"
        if os.environ.get("TMUX"):
            seq = "\x1bPtmux;" + seq.replace("\x1b", "\x1b\x1b") + "\x1b\\"
        try:
            self.term.write(seq)
            self.term.flush()
        except (OSError, ValueError):
            return False
        return True

    def log(self, message: str, level: str = "info") -> None:
        """Write to the debug log (if ``log_file`` was given)."""
        if self._logger:
            getattr(self._logger, level, self._logger.info)(message)

    # --------------------------------------------------------------- errors
    def _guard(self, scene: "Scene | str", phase: str, fn: Callable, *args) -> object:
        """Run a scene callback, applying the error policy."""
        try:
            return fn(*args)
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as exc:  # noqa: BLE001 - every scene error goes through the policy
            who = scene if isinstance(scene, str) else type(scene).__name__
            err = exc if isinstance(exc, SceneError) else SceneError(
                f"{who}.{phase} raised {type(exc).__name__}: {exc}", cause=exc, scene=who, phase=phase)
            self.errors.append(err)
            self.log("".join(traceback.format_exception(exc)), "error")
            if self.on_error == "raise":
                raise err from exc
            if self.on_error == "dialog":
                if phase == "draw" and scene in self.stack:
                    self.stack.remove(scene)  # a scene that can't draw would fail every frame
                if not any(isinstance(sc, ErrorDialog) for sc in self.stack) and self.stack:
                    self.push(ErrorDialog(err))
            self.dirty = True
            return None

    def _guarded_call(self, fn: Callable, *args) -> object:
        """Run a callback (timer, background result) under the error policy."""
        return self._guard(getattr(fn, "__qualname__", "callback"), "callback", fn, *args)

    def _background_error(self, task, exc: BaseException) -> None:
        def fail():
            raise exc
        self._guard(f"task {task.name}", "background", fail)

    # ------------------------------------------------------------ background
    @property
    def background(self):
        """The app's :class:`~hearthglyph.term.tasks.Background` (async loop, callbacks, timers)."""
        bg = self._background
        if bg is None:
            with _BACKGROUND_LOCK:              # threads may ask at the same moment: make exactly one
                if self._background is None:
                    from .tasks import Background
                    self._background = Background(self)
                bg = self._background
        return bg

    def spawn(self, work, on_done: Callable | None = None, on_error: Callable | None = None, name: str | None = None):
        """Run a coroutine in the background; ``on_done(result)`` / ``on_error(exc)`` run on the app's thread.

        Returns a :class:`~hearthglyph.term.tasks.Task` you can check or cancel.
        """
        return self.background.spawn(work, on_done, on_error, name)

    def run_in_thread(self, fn: Callable, *args, on_done: Callable | None = None, on_error: Callable | None = None,
                      name: str | None = None):
        """Run a blocking function on a worker thread; results come back like :meth:`spawn`'s."""
        return self.background.run_in_thread(fn, *args, on_done=on_done, on_error=on_error, name=name)

    def call_soon(self, fn: Callable, *args) -> None:
        """Run ``fn(*args)`` on the app's thread at the next chance. Safe from any thread."""
        self.background.call_soon(fn, *args)

    def call_later(self, delay: float, fn: Callable):
        """Run ``fn()`` once, ``delay`` seconds from now on the app's clock. Returns a cancellable timer."""
        return self.background.add_timer(delay, fn, None)

    def every(self, interval: float, fn: Callable, delay: float | None = None):
        """Run ``fn()`` every ``interval`` seconds (first after ``delay``, default ``interval``)."""
        return self.background.add_timer(interval if delay is None else delay, fn, interval)

    def _pump(self) -> None:
        if self._background is not None and (self._background.calls or self._background.timers):
            self._background.drain()

    def wait_until(self, predicate: Callable[[], bool], timeout: float = 5.0, dt: float | None = None) -> bool:
        """Headless: keep stepping (in real time) until ``predicate()`` is true; False on timeout.

        For tests of apps that wait on background work, such as network connections.
        """
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.step(dt)
            if predicate():
                return True
            time.sleep(0.005)
        return bool(predicate())

    def on_close(self, fn: Callable[[], Any]) -> Callable[[], Any]:
        """Run ``fn()`` when the app closes (after :meth:`run` ends, or on :meth:`close`): for
        stopping commands, closing files and the like. Returns ``fn``, so it works as a decorator."""
        self._closers.append(fn)
        return fn

    def close(self) -> None:
        """Run the :meth:`on_close` functions and stop background work (done for you when
        :meth:`run` ends)."""
        closers, self._closers = self._closers, []
        for fn in reversed(closers):
            try:
                fn()
            except Exception as e:                 # closing must finish, whatever one of these does
                self.log(f"error while closing: {e!r}")
        if self._background is not None:
            self._background.shutdown()
            self._background = None

    # ----------------------------------------------------------------- loop
    def dispatch(self, ev: Event) -> None:
        """Route one event: resize, ctrl+c, global keys, then the top scene."""
        self.dirty = True
        self._last_event = ev
        self.held.feed(ev, self.time)
        if isinstance(ev, KeyboardMode):
            return
        if isinstance(ev, KeyRelease):
            scene = self.scene
            if scene is not None and scene.key_releases:
                self._guard(scene, "handle", scene.handle, ev)
            return
        if isinstance(ev, Resize):
            if self.screen:
                self.screen.resize(max(1, ev.width), max(1, ev.height))
            return
        if isinstance(ev, Key):
            if ev == "ctrl+c":
                self.quit()
                return
            if self.debug and ev == "f12":
                self.show_debug = not self.show_debug
                return
            fn = self.global_keys.get(str(ev))
            if fn:
                fn()
                return
            if self._run_action(ev, early=True):
                return
        scene = self.scene
        if scene is not None:
            used = self._guard(scene, "handle", scene.handle, ev)
            if not used and isinstance(ev, Key) and self.scene is scene:
                if not self._run_action(ev, early=False) and ev == "ctrl+z" and not self._undoes(scene):
                    self.term.suspend()                           # nobody wants it: back to the shell

    @staticmethod
    def _undoes(scene: Scene) -> bool:
        """Does a scene use ctrl+z itself, even if there's nothing to undo just now?"""
        commands = getattr(scene, "commands", None)
        try:
            return any(getattr(c, "key", "") == "ctrl+z" for c in (commands() if callable(commands) else commands or ()))
        except Exception:
            return False

    def _run_action(self, ev: Key, early: bool) -> bool:
        from .keymap import keymaps_for
        for km in keymaps_for(self):
            act = km.match(ev, early)
            if act is not None:
                self._guard(f"action {act.id}", "action", act.run)
                return True
        return False

    @property
    def speed(self) -> float:
        """How fast scene time runs: 1.0 normally, 2.0 twice as fast, 0.5 half. Animations,
        intros and computer players all follow it; toasts and the frame rate don't."""
        return self._speed

    @speed.setter
    def speed(self, value: float) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.1 <= value <= 4.0:
            raise HearthValueError(f"speed must be a number from 0.1 to 4, got {value!r}", value=value)
        self._speed = float(value)

    def update(self, dt: float) -> None:
        """Advance the top scene by ``dt × speed`` seconds and toasts by ``dt``."""
        self.time += dt
        if self.scene is not None:
            self.held.latch_max = getattr(self.scene, "key_latch", None)
        self.held.update(self.time)
        if self.scene is not None:
            self._guard(self.scene, "update", self.scene.update, dt * self._speed)
        if self.toasts:
            for t in self.toasts:
                t.age += dt
            before = len(self.toasts)
            self.toasts = [t for t in self.toasts if t.age < t.ttl]
            self.dirty = self.dirty or len(self.toasts) != before

    def draw(self) -> None:
        """Draw every visible scene and render the frame."""
        if self.screen is None:
            raise StateError("draw() called before the screen exists", hint="call run() or use headless=...")
        t0 = time.perf_counter()
        stack = list(self.stack)
        themes = self.scene_themes(stack)
        saved = _current_theme()
        start = len(stack) - 1
        while start > 0 and not stack[start].opaque:
            start -= 1
        start = max(0, start)
        try:
            if themes:
                _set_theme(themes[start] or saved)
            s = self.screen.begin(_current_theme().base)
            for i in range(start, len(stack)):
                scene = stack[i]
                _set_theme(themes[i] or saved)
                self._guard(scene, "draw", scene.draw, s)
                if scene.post:                    # its passes, before anything above it is drawn
                    self._guard(scene, "post", self._post, scene.post)
            _set_theme((themes[-1] or saved) if themes else saved)   # toasts look like the top scene
            self._draw_toasts(s)
            for overlay in list(self.overlays):
                self._guarded_call(overlay, s)
            if self.post:
                self._post(self.post)
            if self.show_debug:
                self._draw_debug(s)
        finally:
            _set_theme(saved)
        try:
            self.screen.render()
        except OSError as e:
            raise RenderError("could not write to the terminal", cause=e) from e
        self._frame_ms = (time.perf_counter() - t0) * 1000
        self.dirty = False
        if self.recorder is not None:
            self.recorder.capture(self)

    @staticmethod
    def scene_themes(stack: "Sequence[Scene]") -> list:
        """The theme each scene draws in: its own ``theme``, else the nearest one below it that
        has one, else None (the current theme). A dialog over a game takes on the game's look."""
        out, th = [], None
        for scene in stack:
            th = scene.theme or th
            out.append(th)
        return out

    def _post(self, passes) -> None:
        from .post import apply
        apply(self.screen.back, passes, self.time)

    @property
    def frame_ms(self) -> float:
        """How long the latest frame took to draw and write, in milliseconds."""
        return self._frame_ms

    def _draw_toasts(self, s: Surface) -> None:
        th = _current_theme()
        y = 1
        for t in self.toasts[-4:]:
            w = min(s.width - 4, mlen(t.text) + 4)
            x = s.width - w - 2
            st = getattr(th, t.style, th.info)
            s.fill(" ", th.panel, Rect(x, y, w, 1))
            s.text(x, y, "▌", st)
            s.markup(x + 2, y, t.text, th.text)
            y += 1

    def _draw_debug(self, s: Surface) -> None:
        th = _current_theme()
        sc = self.screen
        lines = [
            f"frame {self._frame_ms:5.1f} ms · {sc.frames if sc else 0} frames · {(sc.bytes_written if sc else 0) // 1024} KiB",
            f"size {s.width}×{s.height} · depth {self.term.depth} · fps {self.fps}",
            "stack: " + " › ".join(type(x).__name__ for x in self.stack),
            f"last event: {self._last_event!r}"[:60],
            f"errors: {len(self.errors)}" + (f" · last: {self.errors[-1].message[:40]}" if self.errors else ""),
        ]
        w = min(s.width - 2, max(len(l) for l in lines) + 2)
        r = Rect(s.width - w - 1, s.height - len(lines) - 2, w, len(lines))
        s.fill(" ", "on #000000", r)
        for i, line in enumerate(lines):
            s.text(r.x + 1, r.y + i, line[: w - 2], th.good)

    def run(self) -> None:
        """Run until the stack is empty or :meth:`quit` is called.

        Raises :class:`NotATerminalError` without a terminal (use ``headless=``),
        and :class:`SceneError` (with ``on_error="raise"``) after restoring the terminal."""
        if self.headless:
            raise StateError("a headless App is driven with feed()/step(), not run()")
        if not self.stack:
            raise StateError("nothing to run: push a scene first")
        self.term.require_tty()
        self.running = True
        releases = self.key_releases or any(s.key_releases for s in self.stack)
        with self.term.session(mouse=self.mouse, title=self.title, key_releases=releases, suspend_key=False):
            if any(getattr(s, "mouse_moves", False) for s in self.stack):
                self.term.enable_mouse_moves()
            self.screen = Screen(self.term)
            self.term.on_resume = self.screen.invalidate
            last = time.monotonic()
            next_tick = last + 1.0 / self.fps
            try:
                while self.running and self.stack:
                    self._pump()
                    if self.dirty or (self.scene and self.scene.animated) or self.show_debug:
                        self.draw()
                    timeout = max(0.0, next_tick - time.monotonic())
                    ev = self.term.inkey(timeout)
                    while ev is not None and self.running:
                        self.dispatch(ev)
                        ev = self.term.inkey(0)
                    now = time.monotonic()
                    if now >= next_tick:
                        self.update(min(0.25, now - last))
                        last = now
                        next_tick = max(next_tick + 1.0 / self.fps, now)     # (a scene can change fps)
            except KeyboardInterrupt:
                pass
            finally:
                if self.screen is not None:
                    self.screen.clear_graphics()
                self._finish_recording()
                self.close()

    def _finish_recording(self) -> None:
        """Save a recording when a live app ends (after the terminal is restored, it's reported)."""
        if self.recorder is None:
            return
        try:
            path = self.stop_recording()
        except HearthglyphException as e:
            self._saved_recording = e
        else:
            self._saved_recording = path

    # ------------------------------------------------------------ recording
    def record(self, path, fps: int = 15, max_seconds: float = 600.0, title: str | None = None):
        """Start recording to ``path`` (``.cast`` for asciicast, ``.gif`` for an animated GIF).

        A live app saves the recording when it ends; a headless one when you call
        :meth:`stop_recording`. Returns the :class:`~hearthglyph.term.record.Recorder`.
        """
        from .record import Recorder
        if self.recorder is not None and not self.recorder.stopped:
            raise StateError("already recording", hint="call stop_recording() first")
        self.recorder = Recorder(path, fps, max_seconds, title or self.title)
        if self.screen is not None and not self.dirty:
            self.recorder.capture(self)
        return self.recorder

    def stop_recording(self):
        """Stop recording and save the file; returns its path (``None`` if nothing was recording)."""
        rec, self.recorder = self.recorder, None
        if rec is None or not rec.frames:
            return None
        return rec.save(end=self.time - (rec.start or 0.0) + 1.0 / rec.fps)

    # ------------------------------------------------------------- headless
    def feed(self, *events: "Event | str") -> None:
        """Queue events; strings are key specs (``"enter"``, ``"ctrl+s"``, ``"q"``)."""
        for ev in events:
            self.term.push_event(ev)

    def step(self, dt: float | None = None, frames: int = 1) -> str:
        """Headless: process queued events, advance time, draw. Returns the snapshot."""
        dt = 1.0 / self.fps if dt is None else dt
        if dt < 0:
            raise HearthValueError(f"dt can't be negative ({dt})")
        for _ in range(frames):
            while (ev := self.term.inkey(0)) is not None:
                self.dispatch(ev)
                if not self.stack:
                    break
            if not self.stack:
                break
            self._pump()
            if not self.stack:
                break
            self.update(dt)
            self.draw()
        return self.snapshot()

    def screenshot(self, fmt: str = "svg", title: str | None = None) -> str:
        """The current screen as an SVG image (``fmt="svg"``) or HTML page (``fmt="html"``)."""
        from .export import to_html, to_svg
        if self.screen is None:
            raise StateError("no screen yet")
        if fmt == "svg":
            return to_svg(self.screen.front, title=title or self.title)
        if fmt == "html":
            return to_html(self.screen.front, title=title or self.title or "hearthglyph")
        raise HearthValueError(f"unknown screenshot format {fmt!r}", hint="svg or html")

    def snapshot(self) -> str:
        """The current screen as plain text (headless testing)."""
        if self.screen is None:
            raise StateError("no screen yet")
        return self.screen.front.text()


def _make_logger(path: str | None):
    if not path:
        return None
    import logging
    logger = logging.getLogger(f"hearthglyph.app.{id(path)}")
    logger.setLevel(logging.DEBUG)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False
    return logger


# --------------------------------------------------------------- dialogs
class Dialog(Scene):
    """Modal message box with buttons. ``on_close(value)`` receives the choice."""
    app_keys = False
    opaque = False

    def __init__(self, title: str, body: str, buttons=("OK",), on_close: Callable | None = None,
                 width: int = 52, style: str = "accent"):
        self.title = title
        self.body = body
        self.on_close = on_close
        self.width = width
        self.style = style
        self.menu = Menu([MenuItem(b, b) for b in buttons], on_select=self._choose, marker="› ")

    def _choose(self, item: MenuItem) -> None:
        self.app.pop(self)
        if self.on_close:
            self.on_close(item.value)

    def handle(self, ev) -> bool:
        """Buttons are chosen with arrows, enter or the mouse. Escape picks the last button
        (the only one, or "No"/"Cancel" in a question); ``q`` closes a one-button dialog."""
        if isinstance(ev, Key) and (ev == "escape" or (ev == "q" and len(self.menu.items) == 1)):
            self._choose(self.menu.items[-1])
            return True
        if isinstance(ev, Key) and ev in ("left", "a", "h"):
            self.menu.move(-1)
            return True
        if isinstance(ev, Key) and ev in ("right", "d", "l"):
            self.menu.move(1)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        """Dim the scene below and draw the dialog centred."""
        th = _current_theme()
        w = min(self.width, s.width - 4)
        lines = []
        body = translated(self.body)
        for para in body.split("\n"):
            para = translated(para)
            lines.extend(wrap_plain(para, w - 4) if mlen(para) > w - 4 else [para])
        h = len(lines) + len(self.menu.items) + 4
        r = Rect(0, 0, s.width, s.height).centered(w, h)
        s.recolor("dim")
        inner = panel(s, r, title=self.title, focus=True)
        for i, line in enumerate(lines):
            inner.markup(1, i, line, th.text)
        self.menu.draw(inner.sub(1, len(lines) + 1, inner.width - 2, len(self.menu.items)))


class ErrorDialog(Dialog):
    """Shows a SceneError (used by ``on_error="dialog"``)."""

    def __init__(self, err: SceneError):
        cause = err.cause
        body = f"{type(cause).__name__ if cause else 'Error'}: {cause if cause else err.message}"
        where = f"in {err.context.get('scene', '?')}.{err.context.get('phase', '?')}"
        super().__init__("Something went wrong", f"{body}\n\n[dim]{where}[/]", ("Continue",), width=64)
        self.error = err


def confirm(app: App, title: str, body: str, on_yes: Callable[[], None], yes: str = "Yes", no: str = "No") -> None:
    """Ask a yes/no question in a dialog; ``on_yes()`` runs if the user agrees."""
    app.push(Dialog(title, body, (yes, no), lambda v: on_yes() if v == yes else None))


def alert(app: App, title: str, body: str, on_close: Callable | None = None) -> None:
    """Show a one-button message dialog; ``on_close()`` runs when it is dismissed."""
    app.push(Dialog(title, body, ("OK",), (lambda _v: on_close()) if on_close else None))


def mouse_in(ev: Event, s: Surface) -> bool:
    """True if ``ev`` is a mouse event inside surface ``s``."""
    return isinstance(ev, Mouse) and s.hit(ev.x, ev.y)
