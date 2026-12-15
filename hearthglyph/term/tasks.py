"""Background work for apps: async tasks, threads, timers, and getting results back safely.

The screen and your scenes belong to the app's own thread. Work that waits (network, disk,
slow computations) runs elsewhere, and its results come back to the app's thread, where it's
safe to change scenes and widgets::

    async def fetch_scores():
        ...                                    # runs on the app's asyncio loop, in the background
        return scores

    app.spawn(fetch_scores(), on_done=self.show_scores, on_error=self.show_problem)
    app.run_in_thread(load_big_file, path, on_done=self.loaded)   # a plain blocking function
    app.call_later(2.0, self.hide_banner)                         # once, on the app's clock
    timer = app.every(1.0, self.tick)                             # repeatedly; timer.cancel()
    app.call_soon(fn)                                             # from any thread

``on_done`` and ``on_error`` always run on the app's thread. An error with no ``on_error`` is
handled like an error in a scene (see ``App(on_error=...)``).
"""
from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import inspect
import threading
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from ..errors import HearthTypeError, HearthValueError, StateError

if TYPE_CHECKING:
    from .app import App


class Task:
    """A handle on background work started with :meth:`App.spawn` or :meth:`App.run_in_thread`."""

    def __init__(self, name: str):
        self.name = name
        self.future: concurrent.futures.Future | None = None
        self._done = False
        self._cancelled = False
        self._result: Any = None
        self.error: BaseException | None = None
        self._coro: Any = None
        self._started = False

    @property
    def done(self) -> bool:
        """True once it has finished, failed or been cancelled (as seen by the app's thread)."""
        return self._done

    @property
    def cancelled(self) -> bool:
        """True if it was cancelled."""
        return self._cancelled

    def result(self) -> Any:
        """What it returned. Raises its error if it failed, or StateError if it isn't done."""
        if not self._done:
            raise StateError(f"task {self.name!r} isn't finished", hint="check task.done, or use on_done=")
        if self.error is not None:
            raise self.error
        return self._result

    def cancel(self) -> None:
        """Stop it if it's still running (``on_done``/``on_error`` won't be called)."""
        if not self._done:
            self._cancelled = True
            self._done = True
            if self.future is not None:
                self.future.cancel()
            if self._coro is not None and not self._started:
                try:
                    self._coro.close()                # never started: don't leave it un-awaited
                except (RuntimeError, ValueError):
                    pass

    def __repr__(self) -> str:
        state = "cancelled" if self._cancelled else "failed" if self.error else "done" if self._done else "running"
        return f"<Task {self.name} {state}>"


class Timer:
    """A callback on the app's clock, from :meth:`App.call_later` or :meth:`App.every`."""

    def __init__(self, due: float, fn: Callable[[], Any], interval: float | None):
        self.due, self.fn, self.interval = due, fn, interval
        self.cancelled = False

    def cancel(self) -> None:
        """Stop it from running (again)."""
        self.cancelled = True


class Background:
    """The app's background machinery: an asyncio loop on its own thread, a queue of callbacks
    for the app's thread, and timers. Created on first use."""

    def __init__(self, app: "App"):
        self.app = app
        self.calls: collections.deque = collections.deque()
        self.timers: list[Timer] = []
        self.tasks: set[Task] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.closed = False

    # ------------------------------------------------------------ the loop
    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        """The asyncio loop background tasks run on (started the first time it's needed)."""
        with self._lock:
            if self.closed:
                raise StateError("the app has shut down its background work")
            if self._loop is None:
                ready = threading.Event()

                def run() -> None:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    self._loop = loop
                    ready.set()
                    try:
                        loop.run_forever()
                    finally:
                        pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                        for t in pending:
                            t.cancel()
                        if pending:
                            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                        loop.close()
                self._thread = threading.Thread(target=run, name="hearthglyph-async", daemon=True)
                self._thread.start()
                ready.wait()
            return self._loop  # type: ignore[return-value]

    def call_soon(self, fn: Callable[..., Any], *args: Any) -> None:
        """Run ``fn(*args)`` on the app's thread soon. Safe to call from any thread."""
        self.calls.append((fn, args))
        self.app.dirty = True

    def spawn(self, work: "Awaitable[Any] | Callable[[], Awaitable[Any]]", on_done=None, on_error=None,
              name: str | None = None) -> Task:
        """Run a coroutine on the background loop (see :meth:`App.spawn`)."""
        if inspect.iscoroutinefunction(work):
            work = work()
        if not inspect.isawaitable(work):
            raise HearthTypeError("spawn() needs a coroutine (or an async function)",
                                  hint="use run_in_thread() for an ordinary function", value=work)
        task = Task(name or getattr(work, "__name__", None) or getattr(getattr(work, "cr_code", None),
                                                                    "co_name", "task"))

        async def wrapped():
            task._started = True
            return await work
        task._coro = work
        task.future = asyncio.run_coroutine_threadsafe(wrapped(), self.loop)
        self._watch(task, on_done, on_error)
        return task

    def run_in_thread(self, fn: Callable[..., Any], *args: Any, on_done=None, on_error=None,
                      name: str | None = None) -> Task:
        """Run a blocking function on a worker thread (see :meth:`App.run_in_thread`)."""
        if not callable(fn):
            raise HearthTypeError("run_in_thread() needs a function", value=fn)
        task = Task(name or getattr(fn, "__name__", "thread"))
        loop = self.loop

        async def wrapped():
            return await loop.run_in_executor(None, lambda: fn(*args))
        task.future = asyncio.run_coroutine_threadsafe(wrapped(), loop)
        self._watch(task, on_done, on_error)
        return task

    def _watch(self, task: Task, on_done, on_error) -> None:
        self.tasks.add(task)

        def finished(fut: concurrent.futures.Future) -> None:
            def deliver() -> None:
                self.tasks.discard(task)
                if task._cancelled:
                    return
                task._done = True
                if fut.cancelled():
                    task._cancelled = True
                    return
                exc = fut.exception()
                if exc is not None:
                    task.error = exc
                    if on_error is not None:
                        on_error(exc)
                    else:
                        self.app._background_error(task, exc)
                    return
                task._result = fut.result()
                if on_done is not None:
                    on_done(task._result)
            self.call_soon(deliver)
        task.future.add_done_callback(finished)  # type: ignore[union-attr]

    # ------------------------------------------------------------ timers
    def add_timer(self, delay: float, fn: Callable[[], Any], interval: float | None) -> Timer:
        """A timer on the app's clock (see :meth:`App.call_later` and :meth:`App.every`)."""
        if not callable(fn):
            raise HearthTypeError("a timer needs a function", value=fn)
        for v in (delay, interval):
            if v is not None and (not isinstance(v, (int, float)) or v < 0):
                raise HearthValueError("timer delays must be seconds, 0 or more", value=v)
        if interval is not None and interval <= 0:
            raise HearthValueError("every() needs an interval above 0", value=interval)
        t = Timer(self.app.time + delay, fn, interval)
        self.timers.append(t)
        return t

    # ------------------------------------------------------------- pump
    def drain(self) -> None:
        """Run queued callbacks and due timers (on the app's thread)."""
        for _ in range(len(self.calls)):
            try:
                fn, args = self.calls.popleft()
            except IndexError:
                break
            self.app._guarded_call(fn, *args)
        if self.timers:
            now = self.app.time
            due = [t for t in self.timers if not t.cancelled and t.due <= now]
            for t in due:
                if t.interval is None:
                    t.cancelled = True
                else:
                    t.due = max(t.due + t.interval, now)
                self.app._guarded_call(t.fn)
            self.timers = [t for t in self.timers if not t.cancelled]

    @property
    def busy(self) -> bool:
        """True while tasks are running or callbacks are waiting."""
        return bool(self.tasks or self.calls)

    def shutdown(self, timeout: float = 2.0) -> None:
        """Cancel running tasks and stop the loop thread."""
        with self._lock:
            self.closed = True
            loop, thread = self._loop, self._thread
        for t in list(self.tasks):
            t.cancel()
        self.timers.clear()
        if loop is not None and thread is not None:
            loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout)


__all__ = ["Task", "Timer", "Background"]
