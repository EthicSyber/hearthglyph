"""Running other programs from an app: stream their output live, cancel them, read the exit code.

``run_command`` starts a program and hands each line of its output to your code on the app's
thread, as it arrives. ``ProcessPanel`` is a ready widget for one command (with watch mode, which
reruns it every few seconds and highlights what changed), and ``Jobs``/``JobsPanel`` run several
commands at once with a limit on how many run together.

Example::

    from hearthglyph.term.process import ProcessPanel

    self.panel = ProcessPanel(["ping", "-c", "4", "example.org"])
    self.panel.start(self.app)            # from on_enter; r reruns, c cancels

Commands run directly, not through a shell, unless ``shell=True``: pass a list of arguments
(a string is split like a shell would, on macOS and Linux). Anything still running when the app
closes is stopped.

Many programs hold their output back when it isn't going to a terminal, and only write it in
big chunks or when they finish. Python programs are told not to (``PYTHONUNBUFFERED=1``); for
anything else on macOS and Linux, ``pty=True`` runs the command in a pseudo-terminal so it
writes line by line as it would in a real one.
"""
from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import threading
import time
from collections import deque
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError
from .buffer import Surface
from .color import Style
from .keys import Key, Mouse
from .layout import Rect
from .width import display_width, truncate
from .widgets.basic import T, Widget, scrollbar
from .widgets.data import Column, Table
from .widgets.viewers import LogViewer

__all__ = ["Process", "run_command", "strip_ansi", "ProcessPanel", "Jobs", "Job", "JobsPanel"]

try:
    import pty as _pty
except ImportError:                     # Windows
    _pty = None                         # type: ignore[assignment]


def _set_size(fd: int, cols: int, rows: int) -> None:
    try:
        import fcntl
        import struct
        import termios
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except (ImportError, OSError):
        pass


_ANSI = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")


def strip_ansi(text: str) -> str:
    """``text`` without terminal escape sequences (colours, cursor moves, titles)."""
    return _ANSI.sub("", text)


def _visible(line: str) -> str:
    """What a terminal would show for a line that redraws itself with ``\\r`` (progress bars)."""
    if "\r" in line:
        line = line.rstrip("\r")
        line = line.rsplit("\r", 1)[-1]
    return line


class Process:
    """A program started by :func:`run_command`.

    ``state`` is ``"running"``, ``"done"`` (it exited by itself; see ``returncode``),
    ``"cancelled"`` (stopped with :meth:`cancel`) or ``"failed"`` (it couldn't start; see
    ``error``). ``output`` keeps the last ``max_lines`` lines as ``(stream, text)``.
    """

    def __init__(self, app, command: "str | Sequence[str]", *, cwd: "str | os.PathLike[str] | None",
                 env: dict[str, str] | None, shell: bool, stdin: "str | bytes | None", keep_stdin: bool,
                 on_line: Callable[[str, str], Any] | None, on_exit: Callable[["Process"], Any] | None,
                 merge_stderr: bool, max_lines: int, keep_ansi: bool, grace: float, use_pty: bool = False):
        if max_lines < 1:
            raise HearthValueError("max_lines must be at least 1", value=max_lines)
        self.app = app
        self.command = command
        self.on_line = on_line
        self.on_exit = on_exit
        self.keep_ansi = keep_ansi
        self.grace = grace
        self.output: deque[tuple[str, str]] = deque(maxlen=max_lines)
        self.state = "running"
        self.returncode: int | None = None
        self.error: str | None = None
        self.started = time.monotonic()
        self.ended: float | None = None
        self._pending: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self._posted = False
        self._cancelled = False
        self._finished_reported = False
        self.proc: subprocess.Popen | None = None
        args: Any = command
        if not shell and isinstance(command, str):
            args = shlex.split(command) if os.name != "nt" else command
        if not shell and not args:
            raise HearthValueError("there's no command to run", value=command)
        popen_kw: dict[str, Any] = {}
        if os.name == "nt":
            popen_kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kw["start_new_session"] = True        # its own group, so cancel stops its children too
        full_env = dict(os.environ)
        full_env.setdefault("PYTHONUNBUFFERED", "1")    # Python programs: write as you go, not at exit
        if env is not None:
            full_env.update(env)
        use_pty = use_pty and _pty is not None
        master = slave = None
        if use_pty:
            master, slave = _pty.openpty()                      # type: ignore[union-attr]
            _set_size(slave, 80, 24)
        try:
            if use_pty:
                self.proc = subprocess.Popen(
                    args, cwd=cwd, env=full_env, shell=shell,
                    stdin=subprocess.PIPE if (stdin is not None or keep_stdin) else subprocess.DEVNULL,
                    stdout=slave, stderr=slave, **popen_kw)
            else:
                self.proc = subprocess.Popen(
                    args, cwd=cwd, env=full_env, shell=shell,
                    stdin=subprocess.PIPE if (stdin is not None or keep_stdin) else subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge_stderr else subprocess.PIPE,
                    **popen_kw)
        except (OSError, ValueError) as e:
            for fd in (master, slave):
                if fd is not None:
                    os.close(fd)
            self.state = "failed"
            self.error = _why(e, args)
            self.ended = self.started
            app.call_soon(self._report_exit)
            return
        app.on_close(self.kill)
        if use_pty:
            os.close(slave)                                     # type: ignore[arg-type]
            readers = [threading.Thread(target=self._read_fd, args=(master, "out"), daemon=True)]
        else:
            readers = [threading.Thread(target=self._read, args=(self.proc.stdout, "out"), daemon=True)]
            if not merge_stderr:
                readers.append(threading.Thread(target=self._read, args=(self.proc.stderr, "err"), daemon=True))
        for t in readers:
            t.start()
        if stdin is not None and not keep_stdin:
            threading.Thread(target=self._feed, args=(stdin,), daemon=True).start()
        threading.Thread(target=self._wait, args=(readers,), daemon=True).start()

    # ------------------------------------------------------------------ threads
    def _feed(self, data: "str | bytes") -> None:
        try:
            self.proc.stdin.write(data.encode("utf-8") if isinstance(data, str) else data)  # type: ignore[union-attr]
            self.proc.stdin.close()                                                          # type: ignore[union-attr]
        except (OSError, ValueError):
            pass

    def _read_fd(self, fd: int, stream: str) -> None:
        try:
            self._read_from(fd, stream)                 # a pty ends with an I/O error, not empty reads
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def _read(self, pipe, stream: str) -> None:
        self._read_from(pipe.fileno(), stream)

    def _read_from(self, fd: int, stream: str) -> None:
        buf = b""
        try:
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
                *done, buf = buf.split(b"\n")
                if done:
                    self._push(stream, done)
        except (OSError, ValueError):
            pass
        if buf:
            self._push(stream, [buf])

    def _push(self, stream: str, raw: list[bytes]) -> None:
        lines = []
        for b in raw:
            text = _visible(b.decode("utf-8", errors="replace").rstrip("\r"))
            if not self.keep_ansi:
                text = strip_ansi(text)
            lines.append((stream, text))
        with self._lock:
            self._pending.extend(lines)
            if self._posted:
                return
            self._posted = True
        self.app.call_soon(self._deliver)

    def _deliver(self) -> None:
        with self._lock:
            batch, self._pending = self._pending, []
            self._posted = False
        for stream, text in batch:
            self.output.append((stream, text))
            if self.on_line is not None:
                self.on_line(stream, text)

    def _wait(self, readers: list[threading.Thread]) -> None:
        code = self.proc.wait()                                    # type: ignore[union-attr]
        for t in readers:
            t.join(timeout=5)
        self.returncode = code
        self.ended = time.monotonic()
        self.app.call_soon(self._finish)

    def _finish(self) -> None:
        self._deliver()                                            # any last lines come first
        self.state = "cancelled" if self._cancelled else "done"
        self._report_exit()

    def _report_exit(self) -> None:
        if self._finished_reported:
            return
        self._finished_reported = True
        if self.on_exit is not None:
            self.on_exit(self)

    # ------------------------------------------------------------------ control
    @property
    def running(self) -> bool:
        """True until the program has exited (or failed to start)."""
        return self.state == "running"

    @property
    def ok(self) -> bool:
        """True if it ran and exited with code 0."""
        return self.state == "done" and self.returncode == 0

    @property
    def duration(self) -> float:
        """Seconds it has been running (or ran for)."""
        return (self.ended if self.ended is not None else time.monotonic()) - self.started

    @property
    def pid(self) -> int | None:
        """The process id (``None`` if it never started)."""
        return self.proc.pid if self.proc is not None else None

    def write(self, text: "str | bytes") -> None:
        """Send input to the program (it must have been started with ``stdin=""``)."""
        if self.proc is None or self.proc.stdin is None:
            raise HearthValueError("this command's input isn't open", hint="pass stdin='' to run_command")
        try:
            self.proc.stdin.write(text.encode("utf-8") if isinstance(text, str) else text)
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def close_input(self) -> None:
        """Close the program's input (many programs finish when their input ends)."""
        if self.proc is not None and self.proc.stdin is not None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass

    def cancel(self) -> None:
        """Ask it to stop (SIGTERM to it and its children, or Ctrl+Break on Windows), and force it
        to after ``grace`` seconds if it hasn't."""
        if self.proc is None or self.proc.poll() is not None:
            return
        self._cancelled = True
        self._signal(soft=True)
        timer = threading.Timer(self.grace, self.kill)
        timer.daemon = True
        timer.start()

    def kill(self) -> None:
        """Stop it at once, children included."""
        if self.proc is None or self.proc.poll() is not None:
            return
        self._cancelled = True
        self._signal(soft=False)

    def _signal(self, soft: bool) -> None:
        p = self.proc
        try:
            if os.name == "nt":
                if soft:
                    p.send_signal(signal.CTRL_BREAK_EVENT)          # type: ignore[attr-defined,union-attr]
                else:
                    p.kill()                                        # type: ignore[union-attr]
            else:
                os.killpg(p.pid, signal.SIGTERM if soft else signal.SIGKILL)   # type: ignore[union-attr]
        except (OSError, ValueError, AttributeError):
            try:
                (p.terminate if soft else p.kill)()                 # type: ignore[union-attr]
            except OSError:
                pass

    def text(self) -> str:
        """All kept output as one string."""
        return "\n".join(t for _, t in self.output)

    def __repr__(self) -> str:
        return f"<Process {self.label!r} {self.state}{'' if self.returncode is None else f' {self.returncode}'}>"

    @property
    def label(self) -> str:
        """The command as one line of text."""
        return command_text(self.command)


def command_text(command: "str | Sequence[str]") -> str:
    """A command as one line, quoted the way a shell would need it."""
    if isinstance(command, str):
        return command
    return " ".join(shlex.quote(str(a)) for a in command) if os.name != "nt" else subprocess.list2cmdline(
        [str(a) for a in command])


def _why(e: Exception, args: Any) -> str:
    name = args[0] if isinstance(args, (list, tuple)) and args else str(args).split()[0] if str(args) else "?"
    if isinstance(e, FileNotFoundError):
        return f"{name}: command not found"
    if isinstance(e, PermissionError):
        return f"{name}: permission denied"
    if isinstance(e, NotADirectoryError):
        return f"{name}: the working folder isn't a folder"
    return f"{name}: {e}"


def run_command(app, command: "str | Sequence[str]", *, on_line: Callable[[str, str], Any] | None = None,
                on_exit: Callable[[Process], Any] | None = None, cwd: "str | os.PathLike[str] | None" = None,
                env: dict[str, str] | None = None, shell: bool = False, stdin: "str | bytes | None" = None,
                merge_stderr: bool = False, max_lines: int = 100_000, keep_ansi: bool = False,
                grace: float = 3.0, pty: bool = False) -> Process:
    """Start ``command`` and return its :class:`Process` straight away.

    :param on_line: ``on_line(stream, text)`` for each line, on the app's thread; ``stream`` is
        ``"out"`` or ``"err"``
    :param on_exit: ``on_exit(process)`` once it has finished (or failed to start)
    :param cwd: the folder to run it in
    :param env: extra environment variables (on top of the app's own)
    :param shell: run it through the shell (pipes, ``&&``, wildcards); only for text you trust
    :param stdin: text or bytes to send it (then its input is closed); ``""`` keeps input open
        for :meth:`Process.write`
    :param merge_stderr: send errors down the same stream as output
    :param max_lines: how many lines of output to keep
    :param keep_ansi: keep colour codes in the text (they're removed by default)
    :param grace: seconds :meth:`Process.cancel` waits before forcing the program to stop
    :param pty: run it in a pseudo-terminal (macOS and Linux; ignored on Windows), so it writes
        line by line and keeps its terminal behaviour, colours included. Output and errors then
        arrive together as ``"out"``.

    A program that can't be started (not found, not allowed) doesn't raise: its state is
    ``"failed"`` and ``error`` says why, so the app can show it.
    """
    keep = stdin == "" or stdin == b""
    return Process(app, command, cwd=cwd, env=env, shell=shell, stdin=None if keep else stdin, keep_stdin=keep,
                   on_line=on_line, on_exit=on_exit, merge_stderr=merge_stderr, max_lines=max_lines,
                   keep_ansi=keep_ansi, grace=grace, use_pty=pty)


# ====================================================================== the panel
def _duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"
    m, s = divmod(int(seconds), 60)
    return f"{m}m{s:02d}s" if m < 60 else f"{m // 60}h{m % 60:02d}m"


def _status(proc: Process | None, spinner: str) -> tuple[str, Style]:
    th = T()
    if proc is None:
        return "not started", th.muted
    if proc.state == "running":
        return f"{spinner} running {_duration(proc.duration)}", th.accent
    if proc.state == "failed":
        return f"✗ {proc.error}", th.bad
    if proc.state == "cancelled":
        return f"■ stopped after {_duration(proc.duration)}", th.warn
    if proc.returncode == 0:
        return f"✓ exit 0 · {_duration(proc.duration)}", th.good
    return f"✗ exit {proc.returncode} · {_duration(proc.duration)}", th.bad


SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class ProcessPanel(Widget):
    """One command and its live output: a status line (running, exit code, time) above a
    :class:`LogViewer` of everything it prints (errors in red).

    Keys: ``r`` runs it (again), ``c`` cancels, plus the log viewer's keys.

    :param command: what to run (see :func:`run_command`)
    :param every: watch mode: rerun this many seconds after each run finishes, show the latest
        complete output, and highlight what changed since the run before (like ``watch -d``)
    :param title: shown in the status line instead of the command
    :param run_options: passed to :func:`run_command` (``cwd``, ``env``, ``shell``...)
    """
    can_focus = True

    def __init__(self, command: "str | Sequence[str]", every: float | None = None, title: str | None = None,
                 **run_options: Any):
        super().__init__()
        if every is not None and every <= 0:
            raise HearthValueError("every must be a positive number of seconds", value=every)
        self.command = command
        self.every = every
        self.title = title
        self.run_options = run_options
        self.log = LogViewer()
        self.proc: Process | None = None
        self.app = None
        self.runs = 0
        self.snapshot: list[str] = []        # watch mode: the last complete output
        self.previous: list[str] = []        # ...and the one before it
        self._next_run = None
        self._top = 0
        self._height = 1

    @property
    def watching(self) -> bool:
        """True in watch mode."""
        return self.every is not None

    def start(self, app) -> Process:
        """Run the command (stopping a run that's still going). Call it from ``on_enter``."""
        self.app = app
        if self._next_run is not None:
            self._next_run.cancel()
            self._next_run = None
        if self.proc is not None and self.proc.running:
            self.proc.kill()
        self.runs += 1
        if not self.watching:
            self.log.clear()
        self.proc = run_command(app, self.command, on_line=self._line, on_exit=self._exit, **self.run_options)
        return self.proc

    def cancel(self) -> None:
        """Stop the running command, and in watch mode stop rerunning it."""
        if self._next_run is not None:
            self._next_run.cancel()
            self._next_run = None
        if self.proc is not None:
            self.proc.cancel()

    def _line(self, stream: str, text: str) -> None:
        if not self.watching:
            self.log.add(text, stream)

    def _exit(self, proc: Process) -> None:
        if proc is not self.proc:
            return
        if self.watching:
            self.previous, self.snapshot = self.snapshot, [t for _, t in proc.output]
            if proc.state == "failed":
                self.snapshot = [proc.error or "couldn't start"]
            if proc.state != "cancelled" and self.app is not None:
                self._next_run = self.app.call_later(self.every, lambda: self.start(self.app))
        elif proc.state == "failed":
            self.log.add(proc.error or "couldn't start", "err")

    def changed(self, row: int) -> list[bool]:
        """Watch mode: for each character of snapshot line ``row``, whether it differs from the
        run before (all ``False`` on the first run)."""
        if not self.previous or row >= len(self.snapshot):
            return [False] * (len(self.snapshot[row]) if row < len(self.snapshot) else 0)
        now = self.snapshot[row]
        before = self.previous[row] if row < len(self.previous) else ""
        return [i >= len(before) or before[i] != ch for i, ch in enumerate(now)]

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Key) and self.focused:
            if ev == "r" and self.app is not None:
                self.start(self.app)
                return True
            if ev == "c":
                self.cancel()
                return True
            if self.watching and ev in ("up", "k", "down", "j", "pageup", "pagedown", "home", "end"):
                page = max(1, self._height - 1)
                step = {"up": -1, "k": -1, "down": 1, "j": 1, "pageup": -page, "pagedown": page}.get(str(ev))
                self._top = 0 if ev == "home" else (10 ** 9 if ev == "end" else self._top + (step or 0))
                return True
        if not self.watching:
            self.log.focused = self.focused
            return self.log.handle(ev)
        if isinstance(ev, Mouse) and self._local_mouse(ev) is not None and ev.action in ("scroll_up", "scroll_down"):
            self._top += -3 if ev.action == "scroll_up" else 3
            return True
        return False

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        now = time.monotonic()
        spinner = SPIN[int(now * 10) % len(SPIN)]
        label = self.title or ("$ " + command_text(self.command))
        status, st = _status(self.proc, spinner)
        if self.watching:
            if self.proc is not None and self.proc.state != "running" and self._next_run is not None:
                status += f" · next in {max(0.0, self._next_run.due - self.app.time):.0f}s"
            status = f"every {self.every:g}s · {status}"
        room = max(0, s.width - display_width(status) - 2)
        s.text(0, 0, truncate(label, room), th.title)
        s.text(max(0, s.width - display_width(status)), 0, truncate(status, s.width), st)
        body = s.sub(0, 1, s.width, max(0, s.height - 1))
        self._height = body.height
        if not self.watching:
            self.log.focused = self.focused
            self.log.draw(body)
            return
        lines = self.snapshot
        H = body.height
        self._top = max(0, min(self._top, max(0, len(lines) - H)))
        if not lines:
            body.text(0, 0, "waiting for the first run…" if self.proc and self.proc.running else "no output",
                      th.muted)
            return
        hi = th.highlight
        for y in range(H):
            n = self._top + y
            if n >= len(lines):
                break
            text = truncate(lines[n].expandtabs(4), body.width - 1)
            body.text(0, y, text, th.text)
            marks = self.changed(n)
            for i, ch in enumerate(text):
                if i < len(marks) and marks[i]:
                    body.text(display_width(text[:i]), y, ch, hi)
        scrollbar(body, body.width - 1, 0, H, self._top, H, len(lines))


# ====================================================================== jobs
class Job:
    """One command in :class:`Jobs`."""

    def __init__(self, name: str, command: "str | Sequence[str]", options: dict[str, Any]):
        self.name = name
        self.command = command
        self.options = options
        self.proc: Process | None = None
        self.log = LogViewer()

    @property
    def state(self) -> str:
        """``"waiting"``, then a :class:`Process` state."""
        return "waiting" if self.proc is None else self.proc.state

    def __repr__(self) -> str:
        return f"<Job {self.name!r} {self.state}>"


class Jobs:
    """Run several commands, at most ``limit`` at a time, in the order they were added.

    :param limit: how many may run together
    :param on_change: called (on the app's thread) whenever a job starts or finishes
    :param on_done: called once every job has finished
    """

    def __init__(self, app, limit: int = 4, on_change: Callable[["Job"], Any] | None = None,
                 on_done: Callable[["Jobs"], Any] | None = None):
        if limit < 1:
            raise HearthValueError("limit must be at least 1", value=limit)
        self.app = app
        self.limit = limit
        self.on_change = on_change
        self.on_done = on_done
        self.jobs: list[Job] = []
        self._stopped = False

    def add(self, command: "str | Sequence[str]", name: str | None = None, **options: Any) -> Job:
        """Queue a command (it starts as soon as there's room). ``options`` go to :func:`run_command`."""
        job = Job(name or command_text(command), command, options)
        self.jobs.append(job)
        self._fill()
        return job

    def extend(self, commands: Iterable["str | Sequence[str]"]) -> list[Job]:
        """Queue several commands."""
        return [self.add(c) for c in commands]

    @property
    def running(self) -> list[Job]:
        """Jobs running now."""
        return [j for j in self.jobs if j.state == "running"]

    @property
    def waiting(self) -> list[Job]:
        """Jobs not started yet."""
        return [j for j in self.jobs if j.state == "waiting"]

    @property
    def finished(self) -> bool:
        """True when nothing is running or waiting."""
        return not self.running and not self.waiting

    def counts(self) -> dict[str, int]:
        """How many jobs are in each state (``ok`` and ``failed`` split ``done`` by exit code)."""
        c = {"waiting": 0, "running": 0, "ok": 0, "failed": 0, "cancelled": 0}
        for j in self.jobs:
            if j.state == "done":
                c["ok" if j.proc.returncode == 0 else "failed"] += 1           # type: ignore[union-attr]
            elif j.state == "failed":
                c["failed"] += 1
            else:
                c[j.state] += 1
        return c

    def cancel(self) -> None:
        """Stop everything running and drop everything waiting."""
        self._stopped = True
        self.jobs = [j for j in self.jobs if j.proc is not None]     # the waiting ones never start
        for j in self.jobs:
            if j.proc.running:                                     # type: ignore[union-attr]
                j.proc.cancel()                                    # type: ignore[union-attr]
        self._check_done()

    def _fill(self) -> None:
        if self._stopped:
            return
        for job in self.jobs:
            if len(self.running) >= self.limit:
                break
            if job.proc is None:
                self._start(job)

    def _start(self, job: Job) -> None:
        def line(stream: str, text: str, j: Job = job) -> None:
            j.log.add(text, stream)

        def exit_(proc: Process, j: Job = job) -> None:
            if proc.state == "failed":
                j.log.add(proc.error or "couldn't start", "err")
            if self.on_change:
                self.on_change(j)
            self._fill()
            self._check_done()
        job.proc = run_command(self.app, job.command, on_line=line, on_exit=exit_, **job.options)
        if self.on_change:
            self.on_change(job)

    def _check_done(self) -> None:
        if self.finished and self.jobs and self.on_done:
            done, self.on_done = self.on_done, None          # once
            done(self)


class JobsPanel(Widget):
    """A table of :class:`Jobs` (state, exit code, time) with the selected job's output below.

    Keys: ↑↓ choose a job, ``tab`` moves between the table and the output, ``c`` cancels the
    selected job, ``C`` cancels everything.
    """
    can_focus = True

    def __init__(self, jobs: Jobs):
        super().__init__()
        self.jobs = jobs
        self.table = Table([Column("state", "", width=3), Column("name", "Job"), Column("status", "Status", width=22),
                            Column("time", "Time", width=8, align="right")], [], empty_text="no jobs")
        self.focus_output = False
        self._rows: dict[int, dict[str, Any]] = {}

    @property
    def selected(self) -> Job | None:
        """The job whose output is shown."""
        row = self.table.current
        return row["job"] if row else None

    def _sync(self) -> None:
        rows = []
        for j in self.jobs.jobs:
            row = self._rows.get(id(j))
            if row is None:
                row = self._rows[id(j)] = {"job": j}
            mark, status = _job_mark(j)
            row.update(state=mark, name=j.name, status=status,
                       time=_duration(j.proc.duration) if j.proc is not None else "")
            rows.append(row)
        if [r["job"] for r in rows] != [r["job"] for r in self.table.rows]:
            self.table.set_rows(rows)

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Key) and self.focused:
            if ev == "tab":
                self.focus_output = not self.focus_output
                return True
            if ev == "C":
                self.jobs.cancel()
                return True
            if ev == "c" and self.selected is not None and self.selected.proc is not None:
                self.selected.proc.cancel()
                return True
        job = self.selected
        if self.focus_output and job is not None:
            job.log.focused = self.focused
            return job.log.handle(ev)
        self.table.focused = self.focused
        return self.table.handle(ev)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        self._sync()
        c = self.jobs.counts()
        summary = "  ".join(f"{n} {k}" for k, n in c.items() if n)
        s.text(0, 0, truncate(summary or "no jobs", s.width), th.muted)
        top_h = max(3, min(len(self.jobs.jobs) + 1, (s.height - 1) // 2))
        self.table.focused = self.focused and not self.focus_output
        self.table.draw(s.sub(0, 1, s.width, top_h))
        job = self.selected
        y = 1 + top_h
        if y < s.height:
            s.fill("─", th.border, Rect(0, y, s.width, 1))
            if job is not None:
                s.text(1, y, truncate(f" {job.name} ", max(0, s.width - 2)), th.title)
        if job is not None and y + 1 < s.height:
            job.log.focused = self.focused and self.focus_output
            job.log.draw(s.sub(0, y + 1, s.width, s.height - y - 1))


def _job_mark(j: Job) -> tuple[str, str]:
    if j.proc is None:
        return "·", "waiting"
    if j.proc.state == "running":
        return "▶", "running"
    if j.proc.state == "failed":
        return "✗", j.proc.error or "couldn't start"
    if j.proc.state == "cancelled":
        return "■", "stopped"
    if j.proc.returncode == 0:
        return "✓", "exit 0"
    return "✗", f"exit {j.proc.returncode}"
