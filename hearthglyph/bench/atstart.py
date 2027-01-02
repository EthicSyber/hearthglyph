"""Gathering logs from the moment you sign in, without a window: what ``hearthglyph logs --collect --at-start`` uses.

Each system has something that starts programs by itself, and starts them again if they stop: launchd on macOS, systemd on Linux and the Task
Scheduler on Windows. :class:`AtStart` says what it would set up there (:meth:`~AtStart.plan`), does it (:meth:`~AtStart.set_up`) and takes it
away again (:meth:`~AtStart.take_away`).
"""
from __future__ import annotations

import datetime as _dt
import io
import json
import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from xml.sax.saxutils import escape

from ..term.store import atomic_write, data_dir
from .firewall import Runner, _no_window
from .logs import LogError
from .logstore import StoreError, _private_file

LABEL = "io.github.ethicsyber.hearthglyph.logs"
UNIT = "hearthglyph-logs.service"
#: What it needs to be told, as nothing that starts by itself knows what your terminal knows.
_SETTINGS = ("HEARTHGLYPH_DATA_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME")
_NAMES = {"darwin": "launchd", "win32": "the Task Scheduler"}
_MOST = 1_000_000                                                      # bytes of its own log, before a new one is begun


def _run(command: Sequence[str]) -> tuple[int | None, str, str]:
    try:
        done = subprocess.run(list(command), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="locale", errors="replace", timeout=60, **_no_window())
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)
    return done.returncode, done.stdout, done.stderr


@dataclass(frozen=True)
class Plan:
    """What would be set up.

    :param command: the program that's started, and what it's given
    :param arguments: what ``hearthglyph`` is given, as you'd type it
    :param store: the file that it adds events to
    :param text: what the system is told: a launchd .plist, a systemd unit, or a task
    :param file: where that's written (None on Windows, which keeps it itself)
    :param commands: what's run to set it up and start it
    :param when: when it starts, in words
    :param notes: what's worth knowing first
    """
    command: list[str]
    arguments: list[str]
    store: Path
    text: str
    file: "Path | None"
    commands: list[list[str]]
    when: str
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Standing:
    """What's set up now.

    :param arguments: what ``hearthglyph`` is given (empty if it isn't known)
    :param store: the file it adds events to
    :param running: whether a collector is adding to that now
    :param made: when it was set up
    """
    arguments: list[str]
    store: "Path | None"
    running: bool
    made: "_dt.datetime | None"


def at_work(store: "str | os.PathLike[str]") -> bool:
    """Whether a collector is adding to a store now."""
    import sqlite3
    path = Path(store)
    path = path.with_name(path.name + ".lock")
    if not path.is_file():
        return False
    db = sqlite3.connect(path, timeout=0, isolation_level=None)
    try:
        db.execute("BEGIN EXCLUSIVE")
        db.execute("ROLLBACK")
    except sqlite3.Error as e:
        return "locked" in str(e)
    finally:
        db.close()
    return False


def _systemd_word(text: str, first: bool = False) -> str:
    """One word of a unit's ExecStart."""
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("\n", "\\n").replace("\t", "\\t")
    return '"' + (text if first else text.replace("$", "$$")) + '"'


class AtStart:
    """What starts ``hearthglyph logs`` by itself, on this computer and for this account. There's one at most.

    :param run: runs a command, as for :func:`~hearthglyph.bench.firewall.read_firewalls`
    :param system: ``darwin``, ``linux`` or ``win32`` (this computer's unless you say)
    :param home: the home folder (this account's unless you say)
    :param administrator: whether this is run as an administrator (looked up unless you say)
    """

    def __init__(self, run: Runner = _run, system: str = "", home: "str | os.PathLike[str] | None" = None, administrator: "bool | None" = None):
        from .apply import is_administrator
        self._run = run
        self.system = system or sys.platform
        self.home = Path(home) if home is not None else Path.home()
        self.administrator = is_administrator() if administrator is None else administrator
        self.folder = data_dir("hearthglyph", create=False)
        self.log = self.folder / "collector.log"
        self._notes = self.folder / "at-start.json"
        self._user = os.environ.get("USERNAME", "") if self.system == "win32" else ""
        self.task = f"hearthglyph logs ({self._user})"
        uid = os.getuid() if hasattr(os, "getuid") else 0
        self._domain = f"gui/{uid}"
        self._whole = self.system not in ("darwin", "win32") and self.administrator          # root on Linux: for the whole computer, before anybody signs in
        self.name = _NAMES.get(self.system, "systemd")

    # ---- what would be done
    @property
    def _file(self) -> "Path | None":
        if self.system == "win32":
            return None
        if self.system == "darwin":
            return self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        if self._whole:
            return Path("/etc/systemd/system") / UNIT
        config = os.environ.get("XDG_CONFIG_HOME", "")
        return (Path(config) if os.path.isabs(config) else self.home / ".config") / "systemd" / "user" / UNIT

    def _systemctl(self, *words: str) -> list[str]:
        return ["systemctl", *([] if self._whole else ["--user"]), *words]

    def _schtasks(self, *words: str) -> list[str]:
        return [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "schtasks.exe") if sys.platform == "win32" else "schtasks.exe", *words]

    def _python(self) -> str:
        """The Python that runs this, without a window on Windows."""
        if self.system == "win32":
            quiet = Path(sys.executable).with_name("pythonw.exe")
            if quiet.is_file():
                return str(quiet)
        return sys.executable

    def plan(self, arguments: Sequence[str], store: "str | os.PathLike[str]", files: "Sequence[str | os.PathLike[str]]" = ()) -> Plan:
        """What would be set up. Nothing is changed.

        :param arguments: what ``hearthglyph`` is given: ``["logs", "--collect"]``. It's run from another folder, so files need their whole path
        :param store: the file that it adds events to
        :param files: the files it reads, to say so if the system may keep them from it
        :raises LogError: this system has nothing that hearthglyph can do this with
        """
        self._can()
        settings = [f"{name}={os.path.abspath(os.path.expanduser(os.environ[name]))}" for name in _SETTINGS if os.environ.get(name)]
        if self._whole:
            settings.append(f"HOME={self.home}")
        command = [self._python(), "-m", "hearthglyph", *arguments, "--in-background", *(f"--with-setting={x}" for x in settings)]
        bad = next((x for x in command if any(ord(c) < 32 and c not in "\n\t" for c in x)), None)
        if bad is not None:
            raise LogError(f"{bad!r} has a letter that can't be written down for {self.name}")
        file, notes = self._file, []
        if self.system == "darwin":
            text = plistlib.dumps({"Label": LABEL, "ProgramArguments": command, "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 60,
                                   "WorkingDirectory": str(self.folder)}, sort_keys=False).decode("utf-8")
            commands = [["launchctl", "enable", f"{self._domain}/{LABEL}"], ["launchctl", "bootstrap", self._domain, str(file)]]
            notes.append("macOS says that a program was added that runs in the background, and calls it python. System Settings > General > Login Items has it too, and can turn it off")
            kept_from = [str(x) for x in files if any((self.home / name) in Path(x).parents for name in ("Desktop", "Documents", "Downloads"))]
            if kept_from:
                notes.append(f"macOS may keep programs that start by themselves from files in Desktop, Documents and Downloads: {', '.join(kept_from)}. Another folder is safer")
        elif self.system == "win32":
            text = self._task_text(command)
            commands = [self._schtasks("/create", "/tn", self.task, "/xml", "FILE", "/f"), self._schtasks("/run", "/tn", self.task)]
            if self.administrator:
                notes.append("it runs as an administrator, as this does, and so it can read the Security log, which has the sign-ins. Any program of yours that can change Python's or hearthglyph's "
                             "files could then become an administrator too. To be without that, set it up from a terminal that isn't an administrator's")
            else:
                notes.append("it doesn't run as an administrator, so Windows keeps the Security log from it, which has the sign-ins. To have them, set it up from a terminal that's run as an administrator")
            if not command[0].lower().endswith("pythonw.exe"):
                notes.append("this Python has no pythonw.exe, so there may be an empty window while it runs")
        else:
            where = str(self.folder).replace("%", "%%")
            text = "\n".join(["[Unit]", "Description=hearthglyph gathers logs", "StartLimitIntervalSec=0", "", "[Service]",
                              "ExecStart=" + " ".join(_systemd_word(x, n == 0) for n, x in enumerate(command)), f"WorkingDirectory={where}", "Restart=always", "RestartSec=30", "",
                              "[Install]", f"WantedBy={'multi-user' if self._whole else 'default'}.target", ""])
            commands = [self._systemctl("daemon-reload"), self._systemctl("enable", UNIT), self._systemctl("restart", UNIT)]
            if not self._whole:
                notes.append("it runs while you're signed in. To have it from when the computer starts until it's turned off: loginctl enable-linger")
        when = "when the computer starts" if self._whole else f"when {self._user} signs in" if self._user else "when you sign in"
        return Plan(command, list(arguments), Path(store), text, file, commands, when, notes)

    def _task_text(self, command: list[str]) -> str:
        """The task for Windows. Its second trigger starts it again within five minutes if it has stopped, and does nothing while it runs."""
        domain = os.environ.get("USERDOMAIN", "")
        user = escape(f"{domain}\\{self._user}" if domain else self._user)
        return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>hearthglyph gathers logs. To take it away: hearthglyph logs --not-at-start</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
    <TimeTrigger>
      <Repetition>
        <Interval>PT5M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>{'HighestAvailable' if self.administrator else 'LeastPrivilege'}</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(command[0])}</Command>
      <Arguments>{escape(subprocess.list2cmdline(command[1:]))}</Arguments>
      <WorkingDirectory>{escape(str(self.folder))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""

    def _can(self) -> None:
        if self.system == "darwin" and self.administrator:
            raise LogError("on macOS it starts for an account, when it signs in, so it's set up without sudo")
        if self.system == "win32" and not self._user:
            raise LogError("Windows doesn't say who's signed in: USERNAME is empty")
        if self.system not in ("darwin", "win32") and self._run(["systemctl", "--version"])[0] != 0:
            raise LogError("this computer has no systemd, which is what hearthglyph starts by itself with on Linux", hint="whatever starts programs here can run: hearthglyph logs --collect")

    def check(self) -> None:
        """Whether hearthglyph can be started from any folder, as it will be.

        :raises LogError: it can't
        """
        code, _, err = self._run([sys.executable, "-E", "-c", "import os, sys; os.chdir(sys.argv[1]); import hearthglyph.__main__", str(self.home)])
        if code != 0:
            why = err.strip().splitlines()[-1][:200] if err.strip() else "it didn't say why"
            raise LogError(f"{sys.executable} can't start hearthglyph from another folder: {why}", hint="install it for this Python first: python -m pip install hearthglyph, or in its own folder: python -m pip install -e .")

    # ---- what there is
    def _known(self) -> dict[str, Any]:
        try:
            got = json.loads(self._notes.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return got if isinstance(got, dict) else {}

    def standing(self) -> "Standing | None":
        """What's set up now, or None."""
        if self._file is not None:
            there = self._file.is_file()
        else:
            there = self._run(self._schtasks("/query", "/tn", self.task))[0] == 0
        if not there:
            return None
        known = self._known()
        store = Path(known["store"]) if isinstance(known.get("store"), str) else None
        try:
            made = _dt.datetime.fromisoformat(known["made"])
        except (KeyError, TypeError, ValueError):
            made = None
        arguments = known.get("arguments")
        return Standing([str(x) for x in arguments] if isinstance(arguments, list) else [], store, store is not None and at_work(store), made)

    def said(self, most: int = 5) -> list[str]:
        """The last lines of its own log."""
        try:
            with open(self.log, "rb") as f:
                f.seek(max(0, f.seek(0, os.SEEK_END) - 20_000))
                return f.read().decode("utf-8", "replace").splitlines()[-most:]
        except OSError:
            return []

    # ---- doing it
    def _do(self, command: list[str], what: str) -> None:
        code, out, err = self._run(command)
        if code != 0:
            words = " ".join((err.strip() or out.strip() or f"it stopped with {code}").split())[:300]
            hint = "a terminal that's run as an administrator may be allowed to" if self.system == "win32" and not self.administrator else None
            raise LogError(f"{self.name} couldn't {what}: {words}", hint=hint)

    def _stop(self, patience: float = 25.0) -> None:
        """Stop the one that runs now, and wait until it has."""
        known = self._known().get("store")
        before = isinstance(known, str) and at_work(known)
        if self.system == "darwin":
            code = self._run(["launchctl", "bootout", f"{self._domain}/{LABEL}"])[0]
        elif self.system == "win32":
            code = self._run(self._schtasks("/end", "/tn", self.task))[0]
        else:
            code = self._run(self._systemctl("stop", UNIT))[0]
        until = _time.monotonic() + patience
        while before and code == 0 and at_work(known) and _time.monotonic() < until:
            _time.sleep(0.1)

    def set_up(self, plan: Plan) -> None:
        """Set it up as planned, instead of what there was, and start it.

        :raises LogError: it couldn't be done. What there was before is gone then
        """
        if self.standing() is not None:
            self._stop()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            atomic_write(self._notes, json.dumps({"arguments": plan.arguments, "store": str(plan.store), "made": _dt.datetime.now().astimezone().isoformat(timespec="seconds")}, indent=2))
            if plan.file is not None:
                plan.file.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(plan.file, plan.text)
        except OSError as e:
            raise LogError(f"couldn't write {getattr(e, 'filename', '') or 'what starts it'}: {e.strerror or e}") from None
        try:
            if self.system == "win32":
                with tempfile.TemporaryDirectory(prefix="hearthglyph-") as folder:
                    path = Path(folder) / "task.xml"
                    path.write_bytes(b"\xff\xfe" + plan.text.replace("\n", "\r\n").encode("utf-16-le"))         # the one kind of Unicode that schtasks reads
                    self._do([str(path) if x == "FILE" else x for x in plan.commands[0]], "set it up")
                self._do(plan.commands[1], "start it")
            elif self.system == "darwin":
                self._run(plan.commands[0])                            # it may have been turned off before
                for n in range(20):                                    # launchd can take a moment to let go of the one before
                    try:
                        self._do(plan.commands[1], "set it up")
                        break
                    except LogError:
                        if n == 19:
                            raise
                        _time.sleep(0.5)
            else:
                for command in plan.commands:
                    self._do(command, "start it" if "restart" in command else "set it up")
        except LogError:
            try:
                self.take_away()
            except LogError:
                pass
            raise

    def take_away(self) -> bool:
        """Stop it, and don't start it any more. What's been gathered stays. It says whether there was one.

        :raises LogError: it couldn't be taken away
        """
        if self.standing() is None:
            return False
        self._stop()
        file = self._file
        if file is None:
            self._do(self._schtasks("/delete", "/tn", self.task, "/f"), "take it away")
        else:
            if self.system != "darwin":
                self._run(self._systemctl("disable", UNIT))
            try:
                file.unlink()
            except OSError as e:
                raise LogError(f"couldn't delete {file}: {e.strerror or e}") from None
            if self.system != "darwin":
                self._run(self._systemctl("daemon-reload"))
        self._notes.unlink(missing_ok=True)
        return True


def shown(command: Sequence[str], system: str = "") -> str:
    """A command as it would be typed."""
    return subprocess.list2cmdline(command) if (system or sys.platform) == "win32" else shlex.join(command)


# ------------------------------------------------------------ while it runs unseen
class _OwnLog(io.TextIOBase):
    """What the program says, with the time before each line, in a file only this account can read. It doesn't grow for ever: when it's full it's put
    aside (``collector.log.1``), and a new one is begun."""
    encoding = "utf-8"                                                 # type: ignore[assignment]

    def __init__(self, path: Path, most: int = _MOST):
        self.path, self.most = path, most
        self._lock = threading.RLock()
        self._begun = True                                             # the next letter is a line's first

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        out = []
        with self._lock:
            for line in text.splitlines(keepends=True):
                if self._begun:
                    out.append(f"{_dt.datetime.now():%Y-%m-%d %H:%M:%S}  ")
                out.append(line)
                self._begun = line[-1:] in "\r\n"
            try:
                if self._begun and self.path.exists() and self.path.stat().st_size > self.most:
                    os.replace(self.path, self.path.with_name(self.path.name + ".1"))
                if not self.path.exists():
                    _private_file(self.path)
                with open(self.path, "a", encoding="utf-8", errors="replace") as f:
                    f.write("".join(out))
            except (OSError, StoreError):                              # a full disk mustn't stop it
                pass
        return len(text)


def go_unseen(settings: Sequence[str] = ()) -> None:
    """Take the settings it's been given, and write what's printed to its own log: there's no terminal, and on Windows nowhere to print at all."""
    for x in settings:
        name, _, value = x.partition("=")
        if name in (*_SETTINGS, "HOME") and value:
            os.environ[name] = value
    sys.stdout = sys.stderr = _OwnLog(data_dir("hearthglyph", create=False) / "collector.log")
    sys.stdin = open(os.devnull, encoding="utf-8")


def _program() -> tuple[Any, ...]:
    """Something that's different once hearthglyph's own files are."""
    out = []
    for path in sorted(Path(__file__).resolve().parents[1].rglob("*.py")):
        try:
            st = path.stat()
            out.append((str(path), st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(out)


class Updated:
    """Whether hearthglyph has been updated since this began, so that it can be started anew. It waits until the files have stopped changing.

    :param every: how often to look, in seconds
    """

    def __init__(self, every: float = 30.0, look: Callable[[], "tuple[Any, ...]"] = _program):
        self._look, self._every = look, every
        self._first = self._last = look()
        self._next = _time.monotonic() + every
        self._so = False

    def __call__(self) -> bool:
        if self._so or _time.monotonic() < self._next:
            return self._so
        now = self._look()
        settled, self._last = now == self._last, now
        self._next = _time.monotonic() + self._every
        self._so = settled and now != self._first and any(x[0].endswith("__main__.py") for x in now)
        return self._so


def keep_at_it(do: Callable[[Callable[[], bool]], int], pause: float = 30.0, most: float = 300.0, wait: Callable[[float], Any] = _time.sleep, updated: "Callable[[], bool] | None" = None) -> int:
    """Gather, and if it can't be done, try again after a while, and after a longer one the next time. It ends when it's told to, or when hearthglyph has been
    updated: whatever started it then starts the new one.

    :param do: gathers, until what it's given says to stop
    """
    updated = updated or Updated()
    last, now = "", pause
    while True:
        began = _time.monotonic()
        try:
            code = do(updated)
            if updated():
                print("hearthglyph was updated, so this ends, and the new one starts soon")
            return code
        except (LogError, StoreError, OSError) as e:
            words = f"{e}"
            if _time.monotonic() - began > 300:
                last, now = "", pause
            if words != last:
                print(f"· {words}. It tries again until it can")
            last = words
        until = _time.monotonic() + now
        while _time.monotonic() < until:
            wait(min(now, 5.0))
            if updated():
                print("hearthglyph was updated, so this ends, and the new one starts soon")
                return 0
        now = min(most, now * 2)


def settings_of(words: Mapping[str, Any]) -> list[str]:
    """What ``hearthglyph logs`` is given to gather as these options say: files with their whole path, and never the key."""
    out = ["logs", f"--forward={words['forward']}" if words.get("forward") else "--collect"]

    def whole(x: str) -> str:
        return os.path.abspath(os.path.expanduser(x))
    for name in ("syslog", "receive"):
        if words.get(name):
            out.append(f"--{name}={words[name]}")
    for name in ("allow", "filter", "zone", "limit", "at_least"):
        if words.get(name):
            out.append(f"--{name.replace('_', '-')}={words[name]}")
    if words.get("store_file"):
        out.append(f"--store-file={whole(words['store_file'])}")
    for x in words.get("log_format") or ():
        out.append(f"--log-format={whole(x)}")
    for x in words.get("rules") or ():
        out.append("--rules=" + (x if x in ("own", "fetched", "known", "kept") and not Path(x).exists() else whole(x)))
    for name in ("not_own", "everything", "no_detect"):
        if words.get(name):
            out.append(f"--{name.replace('_', '-')}")
    return out + [whole(x) for x in words.get("args") or ()]
