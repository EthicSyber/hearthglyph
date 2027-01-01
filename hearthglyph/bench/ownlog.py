"""This computer's own log, and any log as it grows: the systemd journal, the macOS log, the Windows event logs, and files.

Nothing is changed. Each system is asked with its own program, for only the time that's wanted:

- Linux: ``journalctl``, or the files in ``/var/log`` where there's no journal. And the audit log, where there is one
- macOS: ``log show`` and ``log stream``. It writes many thousands of lines a minute, most of them, and nearly all the errors, from Apple's own
  background programs. So only what's about signing in and administrator rights, and the errors of other programs, are asked for, unless
  ``everything`` is
- Windows: ``wevtutil``, for the System, Application, Security and Defender logs, and those of PowerShell, Sysmon and some others that this Windows has. Security,
  which has the sign-ins, and Sysmon's need an administrator

::

    got = read_own_log(since=parse_moment("1h"), where="what = sign-in-failed")
    for e in follow_logs():                                 # as it happens
        print(e.when, e.what, e.message)
"""
from __future__ import annotations

import atexit
import datetime as _dt
import os
import platform
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time as _time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Iterator, Sequence

from .firewall import Runner, _no_window, _run
from .logs import Event, LogError, LogFile, Reading, _fits, read_logs

if TYPE_CHECKING:
    from .logformat import LogFormat

__all__ = ["read_own_log", "follow_logs", "own_logs", "own_notes", "CommandLog", "WINDOWS_LOGS"]

_MW = "Microsoft-Windows-"
_ALWAYS = ("System", "Application", "Security", _MW + "Windows Defender/Operational")                      # every Windows has them
_BUSY = (*_ALWAYS, _MW + "Sysmon/Operational", _MW + "PowerShell/Operational", "PowerShellCore/Operational", "Windows PowerShell")
#: The Windows event logs that are read, where there are such: which there are is up to the version of Windows and what's installed.
WINDOWS_LOGS = (*_BUSY, _MW + "Windows Firewall With Advanced Security/Firewall", _MW + "CodeIntegrity/Operational", _MW + "AppXDeploymentServer/Operational",
                _MW + "Bits-Client/Operational", _MW + "DNS Client Events/Operational", _MW + "DNS-Client/Operational", _MW + "TaskScheduler/Operational", _MW + "NTLM/Operational",
                _MW + "WMI-Activity/Operational", _MW + "AppLocker/EXE and DLL", _MW + "AppLocker/MSI and Script", _MW + "AppLocker/Packaged app-Deployment",
                _MW + "AppLocker/Packaged app-Execution", _MW + "Security-Mitigations/KernelMode", _MW + "Security-Mitigations/UserMode",
                _MW + "TerminalServices-LocalSessionManager/Operational", "OpenSSH/Operational", "DNS Server", "MSExchange Management", "Microsoft-IIS-Configuration/Operational")
_AUDIT = "/var/log/audit/audit.log"
_UNIX = ("/var/log/syslog", "/var/log/messages", "/var/log/auth.log", "/var/log/secure", "/var/log/kern.log")
_LOG = "/usr/bin/log"
_MAC_PROGRAMS = ("su", "login", "sshd", "sshd-session", "sshd-auth", "screensharingd", "sysadminctl", "ReportCrash")
_APPLES = ("/System/", "/usr/libexec/", "/usr/sbin/", "/usr/bin/", "/sbin/", "/bin/", "/Library/Apple/", "/kernel")
# A program's own words have the program as their sender. What the system's libraries say inside it is many times more, and says nothing about who did what
_MAC_WANTED = " OR ".join((
    "((messageType == error OR messageType == fault) AND NOT (" + " OR ".join(f'processImagePath BEGINSWITH "{x}"' for x in _APPLES) + "))",
    *(f'(process == "{x}" AND sender == "{x}")' for x in _MAC_PROGRAMS),
    '(process == "sudo" AND (sender == "sudo" OR eventMessage == "Reading config" OR eventMessage CONTAINS "COMMAND="))',
    '(process == "opendirectoryd" AND (eventMessage BEGINSWITH "Authentication succeeded for" OR eventMessage BEGINSWITH "Authentication failed for"))',
    '(process == "sessionlogoutd" AND eventMessage CONTAINS "logout is complete")'))
_MAC_NOTE = "macOS writes so much that only what's about signing in and administrator rights, and other programs' errors, is read: --everything reads it all"
_MAC_SUDO = "since macOS 15, sudo doesn't write down who used it or for which command, only that it was run (admin-tried) and what it refused, unless its settings have the line: Defaults log_allowed"
_OTHERS = "other people's events and the system's: sudo shows them, or being in the adm or systemd-journal group"
_ADMINISTRATOR = "it can only be read in a terminal that's run as administrator"
_WAIT = 0.3                                                            # seconds without a line before what's there is shown


_children: "set[subprocess.Popen[Any]]" = set()


@atexit.register
def _stop_them() -> None:
    """Quitting while a log is being read doesn't leave the program that prints it behind."""
    for child in list(_children):
        try:
            child.kill()
        except OSError:
            pass


class CommandLog(LogFile):
    """A log that a program prints, read as it's gone through.

    :param command: the program and what it's given
    :param name: what to call the log
    :param optional: whether the other logs are worth reading without it
    :param refused: what to say if the program says no
    """

    def __init__(self, command: Sequence[str], name: str, zone: _dt.tzinfo | None = None, optional: bool = False, refused: str = ""):
        super().__init__([], name, zone)
        self.command, self.optional, self.refused = list(command), optional, refused

    def _events(self) -> Iterator[Event]:
        with tempfile.TemporaryFile() as said:
            try:
                child = subprocess.Popen(self.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=said, **_no_window())
            except OSError as e:
                raise LogError(f"{self.name}: {self.command[0]} couldn't be started: {e.strerror or e}") from None
            _children.add(child)
            _asked.append(child.pid)
            try:
                yield from self._bytes(child.stdout)
                code = child.wait()
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait()
                _children.discard(child)
                if child.stdout is not None:
                    child.stdout.close()
            if code:
                said.seek(0)
                words = " ".join(said.read(4000).replace(b"\0", b"").decode("utf-8", "replace").split())
                raise LogError(f"{self.name}: " + (self.refused if self.refused and (code == 5 or not words) else words[:300] or f"{self.command[0]} stopped with {code}"))


def _once(events: Iterable[Event]) -> Iterator[Event]:
    """sudo writes on a Mac that it was run, and a moment later the same again: once is enough."""
    last: dict[int, _dt.datetime] = {}
    for e in events:
        if e.what == "admin-tried" and e.when is not None:
            before = last.get(e.pid)
            if before is not None and abs((e.when - before).total_seconds()) < 60:
                continue
            last = {e.pid: e.when}
        yield e


class _MacLog(CommandLog):
    """The Mac's own log, with only what's asked for."""

    def _events(self) -> Iterator[Event]:
        return _once(super()._events())


# Asking Windows starts a program, and Windows may write down each program that starts: reading its log would fill it with nothing but that
_asked: "deque[int]" = deque(maxlen=400)
_AS_WE_ASK = re.compile(r'"?wevtutil(?:\.exe)?"? qe ("[^"]+"|\S+) /f:RenderedXml /uni:true "?/q:\*')


def _by_us(e: Event) -> bool:
    """Whether it's only about this program asking Windows for its log: this one, or another of hearthglyph's, such as a collector that's at work."""
    names = {"1": ("Image", "ProcessId", "ParentProcessId"), "5": ("Image", "ProcessId", ""), "4688": ("NewProcessName", "NewProcessId", "ProcessId"),
             "4689": ("ProcessName", "ProcessId", "")}.get(str(e.more.get("event"))) if e.log in ("Windows Security", f"Windows {_MW}Sysmon/Operational") else None
    if names is None or str(e.more.get(names[0], "")).lower().rpartition("\\")[2] not in ("wevtutil.exe", "conhost.exe"):
        return False

    def number(name: str) -> int:
        try:
            return int(str(e.more.get(name, "")), 0)
        except ValueError:
            return -1
    if number(names[1]) in _asked or number(names[2]) in _asked:
        return True
    m = _AS_WE_ASK.match(str(e.more.get("CommandLine", "")))
    parent = str(e.more.get("ParentImage") or e.more.get("ParentProcessName") or "").lower().rpartition("\\")[2]
    return m is not None and m[1].strip('"') in WINDOWS_LOGS and re.match(r"(?:python[\w.]*|hearthglyph)\.exe$", parent) is not None


class _WindowsLog(CommandLog):
    """A Windows event log, without what comes of asking for it."""

    def _events(self) -> Iterator[Event]:
        return (e for e in super()._events() if not _by_us(e))


class _AuditLog(LogFile):
    """Linux's audit log beside the system's, which has the sign-ins and sudo already."""

    def __init__(self, source: Any, since: _dt.datetime | None = None, like: Iterable[str] = ()):
        super().__init__(source, "the audit log", like=like)
        self.since, self.optional = since, True

    def _events(self) -> Iterator[Event]:
        for e in super()._events():
            if e.what not in ("sign-in", "sign-in-failed", "sign-out", "unknown-user", "admin", "admin-refused") and (self.since is None or e.when is None or e.when >= self.since):
                yield e


def _audited() -> tuple[bool, str]:
    """Whether there's an audit log that can be read, and what to say if there's one that can't."""
    if os.access(_AUDIT, os.R_OK):
        return True, ""
    return False, "the audit log: it may need sudo" if os.path.isdir(os.path.dirname(_AUDIT)) and not os.access(os.path.dirname(_AUDIT), os.X_OK) or os.path.exists(_AUDIT) else ""


def _windows_logs(run: Runner) -> list[str]:
    """Those of :data:`WINDOWS_LOGS` that this Windows has."""
    code, out, _ = run(["wevtutil", "el"])
    there = {x.strip().lower() for x in out.splitlines()} if code == 0 else set()
    return [x for x in WINDOWS_LOGS if x in _ALWAYS or x.lower() in there]


def _utc(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _windows_command(log: str, query: str, most: int = 0) -> list[str]:
    return ["wevtutil", "qe", log, "/f:RenderedXml", "/uni:true", f"/q:{query}", *(("/rd:true", f"/c:{most}") if most else ())]


def _has_journal(run: Runner) -> tuple[bool, bool]:
    """Whether there's a journal to read, and whether it keeps some of it from you."""
    code, out, err = run(["journalctl", "-n", "1", "-o", "json", "--no-pager"])
    return code == 0 and out.lstrip().startswith("{"), "not seeing messages" in err


def own_notes(everything: bool = False, system: str = "", version: str = "") -> list[str]:
    """What's worth knowing about what this computer's own log leaves out.

    :param version: the version of macOS (this Mac's unless you say)
    """
    if (system or sys.platform) != "darwin":
        return []
    first = (version or platform.mac_ver()[0]).partition(".")[0]
    return ([] if everything else [_MAC_NOTE]) + ([_MAC_SUDO] if first.isdigit() and int(first) >= 15 else [])


def own_logs(since: _dt.datetime, until: _dt.datetime | None = None, everything: bool = False, most: int = 200_000, run: Runner = _run,
             system: str = "") -> tuple[list[LogFile], list[str], list[str]]:
    """This computer's logs, ready to be read, with what's worth knowing about them and what can't be read.

    :raises LogError: there's none here that can be read
    """
    system = system or sys.platform
    if system == "darwin":
        command = [_LOG, "show", "--style", "ndjson", "--start", since.astimezone().strftime("%Y-%m-%d %H:%M:%S%z")]
        command += ["--end", until.astimezone().strftime("%Y-%m-%d %H:%M:%S%z")] if until else []
        return [CommandLog(command, "this Mac") if everything else _MacLog([*command, "--predicate", _MAC_WANTED], "this Mac")], own_notes(everything, system), []
    if system == "win32":
        query = f"*[System[TimeCreated[@SystemTime>='{_utc(since)}'" + (f" and @SystemTime<'{_utc(until)}'" if until else "") + "]]]"
        return [_WindowsLog(_windows_command(x, query, most), f"the {x} log", optional=True, refused=_ADMINISTRATOR) for x in _windows_logs(run)], [], []
    there, kept_back = _has_journal(run)
    audited, no_audit = _audited()
    more: list[LogFile] = [_AuditLog(_AUDIT, since)] if audited else []
    problems = [_OTHERS] if kept_back else []
    problems += [no_audit] if no_audit else []
    if there:
        command = ["journalctl", "-o", "json", "--no-pager", "-n", str(most), "--since", f"@{since.timestamp():.0f}"]
        command += ["--until", f"@{until.timestamp():.0f}"] if until else []
        return [CommandLog(command, "this computer"), *more], [], problems
    logs = [LogFile(x) for x in _UNIX if os.path.exists(x)]
    if not logs:
        raise LogError("there's no log here that it knows", hint="it looks for the systemd journal, and for syslog, messages, auth.log and secure in /var/log")
    for log in logs:
        log.optional = True
    return logs + more, [], problems


def read_own_log(since: _dt.datetime | None = None, until: _dt.datetime | None = None, where: str = "", everything: bool = False, most: int = 200_000, run: Runner = _run,
                 system: str = "") -> Reading:
    """Read this computer's own log.

    :param since: from when (the last hour on macOS, and the last day elsewhere, unless you say)
    :param until: until when (now, unless you say)
    :param where: keep only what fits a filter (see :func:`~hearthglyph.bench.logs.read_logs`)
    :param everything: on macOS, everything it writes, not only sign-ins, administrator rights and other programs' errors
    :param most: how many events to keep: the latest
    :raises LogError: there's none that can be read
    :raises QueryError: the filter can't be read, or names a field that no event has
    """
    mac = (system or sys.platform) == "darwin"
    if since is None:
        since = (until or _dt.datetime.now().astimezone()) - _dt.timedelta(hours=1 if mac else 24)
    logs, notes, problems = own_logs(since, until, everything, most, run, system)
    got = read_logs(logs, where, since, until, most=most)
    got.notes += notes
    got.problems += problems
    return got


# ------------------------------------------------------------------ as it happens
Stop = Callable[[], bool]


def _printed(command: Sequence[str], stop: Stop) -> Iterator["str | None"]:
    """The lines a program prints, as it prints them, with a None when there's nothing more for now."""
    said = tempfile.TemporaryFile()
    try:
        child = subprocess.Popen(list(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=said, text=True, encoding="utf-8", errors="replace", **_no_window())
    except OSError as e:
        said.close()
        raise LogError(f"{command[0]} couldn't be started: {e.strerror or e}") from None
    _children.add(child)
    lines: "queue.Queue[str | None]" = queue.Queue(20_000)

    def listen() -> None:
        assert child.stdout is not None
        for line in child.stdout:
            while not over.is_set():
                try:
                    lines.put(line, timeout=0.5)
                    break
                except queue.Full:
                    continue
        while not over.is_set():
            try:
                lines.put(None, timeout=0.5)
                break
            except queue.Full:
                continue
    over = threading.Event()
    reader = threading.Thread(target=listen, daemon=True, name="log")
    reader.start()
    try:
        while not stop():
            try:
                line = lines.get(timeout=_WAIT)
            except queue.Empty:
                yield None
                continue
            if line is None:                                           # it has ended, which it shouldn't
                yield None
                child.wait()
                said.seek(0)
                words = " ".join(said.read(4000).decode("utf-8", "replace").split())
                raise LogError(f"{command[0]} stopped" + (f": {words[:300]}" if words else ""))
            yield line
    finally:
        over.set()
        child.terminate()
        child.wait()
        _children.discard(child)
        reader.join(2)
        if child.stdout is not None and not reader.is_alive():
            child.stdout.close()
        said.close()


def _added(path: Path, stop: Stop) -> Iterator["str | None"]:
    """The lines added to a file from now on, with a None when there's nothing more for now. If it's started afresh, from its beginning."""
    try:
        f = path.open("rb")
    except OSError as e:
        raise LogError(f"can't read {path}: {e.strerror or e}", hint="it may need sudo" if isinstance(e, PermissionError) else None) from None
    try:
        f.seek(0, os.SEEK_END)
        rest = b""
        while not stop():
            got = f.read(1 << 20)
            if got:
                *lines, rest = (rest + got).split(b"\n")
                for line in lines:
                    yield line.decode("utf-8", "replace")
                if len(rest) > 1 << 20:                                # no end in sight
                    yield rest.decode("utf-8", "replace")
                    rest = b""
                continue
            try:
                now = path.stat()
                if now.st_size < f.tell() or not os.path.samestat(now, os.fstat(f.fileno())):
                    new = path.open("rb")
                    f.close()
                    f = new
                    if rest:
                        yield rest.decode("utf-8", "replace")
                        rest = b""
                    continue
            except OSError:
                pass                                                   # between two files: it'll be there in a moment
            yield None
            _time.sleep(_WAIT)
    finally:
        f.close()


def _earlier(path: Path) -> list[str]:
    """The first lines of a file and the last, to tell its kind by. The first can say which column is which."""
    try:
        with path.open("rb") as f:
            first = f.read(4096)
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 40_000))
            last = f.read()
    except OSError:
        return []                                                      # what follows it says why
    if first[:2] in (b"\x1f\x8b", b"\xff\xfe", b"\xfe\xff") or b"\0" in first or first.lstrip()[:1] in (b"<", b"["):
        raise LogError(f"{path} can't be followed", hint="only a log in plain text, a line to an event, can")
    top = first.decode("utf-8", "replace").split("\n")[:-1][:20] if size > 40_000 else []
    return top + last.decode("utf-8", "replace").split("\n")[1 if size > 40_000 else 0:][-200:]


def _windows_new(log: str, stop: Stop, every: float = 2.0) -> Iterator[Event]:
    """What's added to a Windows event log from now on. wevtutil can't wait for it, so it's asked again and again, by number."""
    def ask(query: str, most: int = 0) -> list[Event]:
        return list(CommandLog(_windows_command(log, query, most), f"the {log} log", refused=_ADMINISTRATOR))

    def latest() -> int:
        got = ask("*", 1)
        return got[0].more.get("record", 0) if got else 0
    at, turn = latest(), 0
    while not stop():
        for _ in range(max(1, round(every / 0.1))):
            if stop():
                return
            _time.sleep(0.1)
        turn += 1
        new = ask(f"*[System[EventRecordID>{at}]]")
        yield from (e for e in new if not _by_us(e))
        if new:
            at = max(at, *(e.more.get("record", 0) for e in new))
        elif turn % 10 == 0:                                           # numbers start again once it's been cleared
            at = min(at, latest())


def _sources(paths: Sequence["str | os.PathLike[str]"], everything: bool, zone: _dt.tzinfo | None, stop: Stop, run: Runner, system: str,
             formats: "Sequence[LogFormat] | None" = None) -> list[tuple[Iterable[Event], bool]]:
    """What to listen to, each with whether the others are worth having without it."""
    if paths:
        found: list[tuple[Iterable[Event], bool]] = []
        for p in paths:
            path = Path(p).expanduser()
            if not path.is_file():
                raise LogError(f"{p} is a folder" if path.is_dir() else f"there's no file called {p}", hint="name the files in it that are to be followed" if path.is_dir() else None)
            found.append((LogFile(_added(path, stop), str(p), zone, like=_earlier(path), formats=formats), False))
        return found
    system = system or sys.platform
    if system == "darwin":
        lines = _printed([_LOG, "stream", "--style", "ndjson", *(() if everything else ("--predicate", _MAC_WANTED))], stop)
        return [(LogFile(lines, "this Mac") if everything else _once(LogFile(lines, "this Mac")), False)]
    if system == "win32":
        return [(_windows_new(x, stop, 2.0 if x in _BUSY else 30.0), True) for x in _windows_logs(run)]     # each time is a program started, and little happens in most
    audit = Path(_AUDIT)
    more: list[tuple[Iterable[Event], bool]] = [(_AuditLog(_added(audit, stop), like=_earlier(audit)), True)] if _audited()[0] else []
    if _has_journal(run)[0]:
        return [(LogFile(_printed(["journalctl", "-f", "-n", "0", "-o", "json"], stop), "this computer"), False), *more]
    files = [Path(x) for x in _UNIX if os.path.exists(x)]
    if not files:
        raise LogError("there's no log here that it knows", hint="name a file to follow")
    return [(LogFile(_added(x, stop), str(x), zone, like=_earlier(x)), True) for x in files] + more


def follow_logs(paths: Sequence["str | os.PathLike[str]"] = (), where: str = "", everything: bool = False, zone: _dt.tzinfo | None = None, stop: Stop = lambda: False,
                problem: Callable[[str], Any] = lambda words: None, run: Runner = _run, system: str = "",
                formats: "Sequence[LogFormat] | None" = None) -> Iterator[Event]:
    """Events as they happen, from now on, until ``stop()`` says so: this computer's own, or those added to files.

    :param paths: the files to follow (this computer's own log unless you give some)
    :param where: give only what fits a filter
    :param everything: on macOS, everything it writes
    :param zone: the time zone of times that don't say theirs
    :param problem: what's told about a log that can't be followed when others can
    :param formats: formats of your own to read the files with, as for :class:`~hearthglyph.bench.logs.LogFile`
    :raises LogError: none of them can be followed, or one that's named can't
    :raises QueryError: the filter can't be read
    """
    fits = _fits(where)
    over = threading.Event()
    found: "queue.Queue[Any]" = queue.Queue(10_000)

    def enough() -> bool:
        return over.is_set() or stop()

    def give(x: Any) -> None:
        while not over.is_set():
            try:
                found.put(x, timeout=0.5)
                return
            except queue.Full:
                continue

    def listen(source: Iterable[Event], optional: bool) -> None:
        try:
            for e in source:
                if over.is_set():
                    break
                if fits(e):
                    give(e)
            give((None, optional))
        except Exception as e:                                         # noqa: BLE001 - it's raised again where it can be seen
            give((e, optional))
        finally:
            getattr(source, "close", lambda: None)()
    threads = [threading.Thread(target=listen, args=x, daemon=True, name="follow a log") for x in _sources(paths, everything, zone, enough, run, system, formats)]
    for t in threads:
        t.start()
    going = len(threads)
    try:
        while going and not stop():
            try:
                got = found.get(timeout=0.2)
            except queue.Empty:
                continue
            if isinstance(got, Event):
                yield got
                continue
            going -= 1
            error, optional = got
            if error is not None:
                if not optional or not going or not isinstance(error, LogError):
                    raise error
                problem(error.message)
    finally:
        over.set()
        for t in threads:
            t.join(3)
