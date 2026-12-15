"""Running programs: run_command, ProcessPanel (with watch mode), Jobs/JobsPanel, app.on_close."""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Scene
from hearthglyph.term.process import Jobs, JobsPanel, ProcessPanel, run_command, strip_ansi

PY = sys.executable
posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX process groups and signals")


def py(code: str) -> list[str]:
    return [PY, "-c", code]


def make_app(size=(80, 20)) -> App:
    return App(Scene(), headless=size)


class Show(Scene):
    def __init__(self, widget):
        self.w = widget
        widget.focused = True

    def handle(self, ev):
        return self.w.handle(ev)

    def draw(self, s):
        self.w.draw(s)


def finish(app, proc, timeout=10.0):
    assert app.wait_until(lambda: not proc.running, timeout=timeout), f"{proc} didn't finish"


# ------------------------------------------------------------------ run_command
def test_output_streams_with_which_stream_it_came_from():
    app = make_app()
    seen, done = [], []
    code = ("import sys\nprint('one', flush=True)\nprint('oops', file=sys.stderr, flush=True)\n"
            "sys.stdout.write('pro\\rprogress 100%\\n')\nsys.stdout.write('\\x1b[31mred\\x1b[0m\\n')\n"
            "sys.stdout.write('no newline at the end')\nsys.exit(3)")
    proc = run_command(app, py(code), on_line=lambda s, t: seen.append((s, t)), on_exit=done.append)
    finish(app, proc)
    assert proc.state == "done" and proc.returncode == 3 and not proc.ok and done == [proc]
    assert ("err", "oops") in seen
    outs = [t for s, t in seen if s == "out"]
    assert outs == ["one", "progress 100%", "red", "no newline at the end"]
    assert proc.text().count("\n") == len(proc.output) - 1 and proc.duration > 0 and proc.pid


def test_ok_merge_keep_ansi_and_env():
    app = make_app()
    proc = run_command(app, py("import os,sys; print('\\x1b[1mbold\\x1b[0m'); print(os.environ['HG_X'], file=sys.stderr)"),
                       merge_stderr=True, keep_ansi=True, env={"HG_X": "from-env"})
    finish(app, proc)
    texts = sorted(t for _, t in proc.output)          # the two lines may come in either order
    assert proc.ok and [s for s, _ in proc.output] == ["out", "out"]
    assert texts[0].startswith("\x1b[1m") and texts[1] == "from-env"


def test_programs_that_cannot_start_are_reported_not_raised(tmp_path):
    app = make_app()
    exits = []
    p = run_command(app, ["definitely-not-a-real-command-hg"], on_exit=exits.append)
    assert p.state == "failed" and "command not found" in p.error and not p.running
    app.step()
    assert exits == [p] and p.pid is None
    q = run_command(app, py("print(1)"), cwd=tmp_path / "missing")
    assert q.state == "failed"
    with pytest.raises(HearthValueError):
        run_command(app, [])
    with pytest.raises(HearthValueError):
        run_command(app, py("pass"), max_lines=0)


def test_input_once_or_kept_open():
    app = make_app()
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    p = run_command(app, py(echo), stdin="a\nb\n")
    finish(app, p)
    assert [t for _, t in p.output] == ["got a", "got b"]
    q = run_command(app, py(echo), stdin="")
    q.write("hello\n")
    assert app.wait_until(lambda: any("got hello" in t for _, t in q.output), timeout=10)
    q.close_input()
    finish(app, q)
    assert q.ok
    r = run_command(app, py("pass"))
    with pytest.raises(HearthValueError):
        r.write("x")
    finish(app, r)


def test_cancel_stops_a_long_command():
    app = make_app()
    p = run_command(app, py("import time; time.sleep(30)"))
    time.sleep(0.2)
    p.cancel()
    finish(app, p, timeout=10)
    assert p.state == "cancelled" and p.duration < 10
    p.cancel()                                           # again: nothing happens


@posix_only
def test_cancel_forces_a_stubborn_command_and_its_children(tmp_path):
    app = make_app()
    stubborn = py("import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('ready', flush=True)\ntime.sleep(30)")
    p = run_command(app, stubborn, grace=0.3)
    assert app.wait_until(lambda: p.output, timeout=10)
    p.cancel()
    finish(app, p, timeout=10)
    assert p.state == "cancelled"
    pidfile = tmp_path / "child.pid"
    q = run_command(app, f"sleep 30 & echo $! > {pidfile}; wait", shell=True)
    assert app.wait_until(lambda: pidfile.exists() and pidfile.read_text("utf-8").strip(), timeout=10)
    child = int(pidfile.read_text("utf-8"))
    q.cancel()
    finish(app, q, timeout=10)
    deadline = time.monotonic() + 5
    while alive(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not alive(child)                              # the shell's child went too


def alive(pid: int) -> bool:
    """True if ``pid`` is running (a zombie, dead but not yet reaped, doesn't count)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = f"/proc/{pid}/stat"
    if os.path.exists(stat):
        try:
            with open(stat, encoding="utf-8") as f:
                return f.read().rsplit(")", 1)[-1].split()[0] != "Z"
        except OSError:
            return False
    return True


@posix_only
def test_shell_pipes_and_string_commands():
    app = make_app()
    p = run_command(app, "echo hearth | tr e E", shell=True)
    q = run_command(app, "echo 'two words'")
    finish(app, p)
    finish(app, q)
    assert p.output[0][1] == "hEarth" and q.output[0][1] == "two words"


def test_closing_the_app_stops_what_is_running():
    app = make_app()
    p = run_command(app, py("import time; time.sleep(30)"))
    time.sleep(0.1)
    app.close()
    deadline = time.monotonic() + 10
    while p.proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert p.proc.poll() is not None


def test_python_programs_stream_live_even_when_piped(monkeypatch):
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)
    app = make_app()
    p = run_command(app, py("import time\nprint('first')\ntime.sleep(3)\nprint('second')"))
    assert app.wait_until(lambda: p.output, timeout=10)
    assert p.running and [t for _, t in p.output] == ["first"]     # arrived before the program ended
    p.cancel()
    finish(app, p)
    q = run_command(app, py("import os; print(os.environ.get('PYTHONUNBUFFERED'))"), env={"PYTHONUNBUFFERED": ""})
    finish(app, q)
    assert q.output[0][1] == ""                         # yours wins


@posix_only
def test_pty_mode_looks_like_a_terminal():
    app = make_app()
    code = ("import os, sys\nprint(sys.stdout.isatty(), os.get_terminal_size().columns)\n"
            "print('to stderr', file=sys.stderr)")
    p = run_command(app, py(code), pty=True)
    finish(app, p)
    assert p.ok
    texts = [t for _, t in p.output]
    assert texts[0] == "True 80" and "to stderr" in texts and {s for s, _ in p.output} == {"out"}
    q = run_command(app, py("import time; time.sleep(30)"), pty=True)
    time.sleep(0.2)
    q.cancel()
    finish(app, q)
    assert q.state == "cancelled"


def test_output_is_bounded():
    app = make_app()
    p = run_command(app, py("for i in range(500): print(i)"), max_lines=50)
    finish(app, p)
    assert len(p.output) == 50 and p.output[-1][1] == "499"


def test_strip_ansi():
    assert strip_ansi("\x1b[1;31mred\x1b[0m \x1b]0;title\x07x\x1b[2K") == "red x"


# ------------------------------------------------------------------ the panel
def test_process_panel_runs_reruns_and_shows_errors():
    panel = ProcessPanel(py("import sys; print('built'); print('bad', file=sys.stderr); sys.exit(2)"), title="$ make")
    app = App(Show(panel), headless=(60, 8))
    app.step()
    assert "not started" in app.step()
    panel.start(app)
    finish(app, panel.proc)
    screen = app.step()
    assert "$ make" in screen and "exit 2" in screen and "built" in screen and "bad" in screen
    # output and errors come down separate pipes, so either may arrive first
    assert sorted((st, x) for x, _, st in panel.log.lines) == [("err", "bad"), ("out", "built")]
    app.feed("r")
    app.step()
    finish(app, panel.proc)
    assert panel.runs == 2 and len(panel.log.lines) == 2          # a rerun starts a fresh log
    broken = ProcessPanel(["no-such-command-hg"])
    app2 = App(Show(broken), headless=(60, 6))
    broken.start(app2)
    app2.step()
    assert "command not found" in app2.step()


def test_process_panel_cancel_key():
    panel = ProcessPanel(py("import time; time.sleep(30)"))
    app = App(Show(panel), headless=(60, 6))
    panel.start(app)
    app.step()
    assert "running" in app.step()
    time.sleep(0.2)
    app.feed("c")
    app.step()
    finish(app, panel.proc)
    assert "stopped" in app.step()


def test_watch_mode_reruns_and_marks_changes(tmp_path):
    counter = tmp_path / "n"
    counter.write_text("0", encoding="utf-8")
    code = (f"import pathlib\np = pathlib.Path({str(counter)!r})\nn = int(p.read_text()) + 1\np.write_text(str(n))\n"
            "print('static line')\nprint(f'count {n}')")
    panel = ProcessPanel(py(code), every=0.3)
    app = App(Show(panel), headless=(60, 8))
    panel.start(app)
    assert app.wait_until(lambda: panel.runs >= 3 and not panel.proc.running and len(panel.snapshot) == 2,
                          timeout=20)
    assert panel.snapshot[0] == "static line" and panel.snapshot[1].startswith("count ")
    assert not any(panel.changed(0)) and any(panel.changed(1))
    screen = app.step()
    assert "every 0.3s" in screen and "static line" in screen
    runs = panel.runs
    panel.cancel()
    app.wait_until(lambda: False, timeout=1.0)
    assert panel.runs == runs                            # cancelling stops the reruns
    assert panel.changed(99) == []
    with pytest.raises(HearthValueError):
        ProcessPanel("x", every=0)


# ------------------------------------------------------------------ jobs
def test_jobs_respect_the_limit_and_report():
    app = make_app()
    most = [0]
    finished = []

    def change(job):
        most[0] = max(most[0], len(jobs.running))
    jobs = Jobs(app, limit=2, on_change=change, on_done=finished.append)
    for n in range(5):
        jobs.add(py(f"import time,sys; print('job {n}'); time.sleep(0.2); sys.exit({1 if n == 2 else 0})"),
                 name=f"job {n}")
    assert len(jobs.running) == 2 and len(jobs.waiting) == 3
    assert app.wait_until(lambda: jobs.finished, timeout=30)
    app.step()
    assert most[0] == 2 and finished == [jobs]
    assert jobs.counts() == {"waiting": 0, "running": 0, "ok": 4, "failed": 1, "cancelled": 0}
    assert [x for x, *_ in jobs.jobs[3].log.lines] == ["job 3"]
    with pytest.raises(HearthValueError):
        Jobs(app, limit=0)


def test_jobs_cancel_and_failures():
    app = make_app()
    jobs = Jobs(app, limit=1)
    jobs.extend([py("import time; time.sleep(30)"), py("print('never')"), ["no-such-command-hg"]])
    time.sleep(0.2)
    jobs.cancel()
    assert app.wait_until(lambda: jobs.finished, timeout=10)
    assert len(jobs.jobs) == 1 and jobs.counts()["cancelled"] == 1
    bad = Jobs(app, limit=3)
    bad.add(["no-such-command-hg"])
    bad.add(py("print('fine')"))
    assert app.wait_until(lambda: bad.finished, timeout=10)
    c = bad.counts()
    assert c["failed"] == 1 and c["ok"] == 1


def test_jobs_panel_draws_and_moves():
    app0 = make_app()
    jobs = Jobs(app0, limit=2)
    for n in range(4):
        jobs.add(py(f"print('output of {n}')"), name=f"task-{n}")
    panel = JobsPanel(jobs)
    app = App(Show(panel), headless=(70, 18))
    app.background                                       # share one clock-and-queue: use app0's work
    assert app0.wait_until(lambda: jobs.finished, timeout=20)
    screen = app.step()
    assert "4 ok" in screen and "task-0" in screen and "exit 0" in screen
    app.feed("down", "down")
    screen = app.step()
    assert panel.selected.name == "task-2" and "output of 2" in screen
    app.feed("tab", "up", "tab", "C")
    app.step()
    for size in ((20, 5), (200, 50)):
        App(Show(panel), headless=size).step()


# ------------------------------------------------------------------ app plumbing
def test_on_close_runs_in_reverse_and_survives_errors():
    app = make_app()
    order = []
    app.on_close(lambda: order.append("first"))

    @app.on_close
    def boom():
        order.append("boom")
        raise RuntimeError("no")
    app.on_close(lambda: order.append("last"))
    app.close()
    assert order == ["last", "boom", "first"]
    app.close()
    assert order == ["last", "boom", "first"]            # each runs once


def test_calls_from_many_threads_at_once_are_never_lost():
    """Regression: the background machinery was created lazily without a lock, so threads that
    asked for it at the same moment could each make one and queued calls were lost."""
    lost = 0
    for _ in range(100):
        app = make_app()
        got: list[int] = []
        barrier = threading.Barrier(8)

        def go(n, app=app, got=got, barrier=barrier):
            barrier.wait()
            app.call_soon(got.append, n)
        threads = [threading.Thread(target=go, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        app.step()
        lost += 8 - len(got)
        app.close()
    assert lost == 0
