"""Keep gathering events into the store: this computer's own log, files as they grow, and syslog that routers and other devices send.

It carries on where it left off. How far each file has been read is kept in the store, together with the events that came from it, so that nothing is
missed or added twice when it's stopped, even in the middle. This computer's own log is asked for what there was since the last time. With ``rules``, detection rules
watch what's gathered, and what they find is kept beside it (:meth:`~hearthglyph.bench.logstore.LogStore.alerts`).

::

    collector = Collector(files=["/var/log/nginx/access.log"], syslog=[("", 5514)])
    collector.run(stop=lambda: False)

Syslog has no passwords: whoever can reach the port can send events in anybody's name. So it's only taken from private addresses unless you say
otherwise, each event has its sender's address in ``sender``, and one sender can't send without end.
"""
from __future__ import annotations

import datetime as _dt
import ipaddress
import os
import platform
import re
import socket
import stat
import sys
import threading
import time as _time
from collections import OrderedDict, deque
from dataclasses import dataclass
from hashlib import blake2b
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Iterator, Sequence

from .firewall import Runner, _run
from .logs import Event, LogError, LogFile, _fits, _Lines, _words
from .logstore import LogStore, StoreError, _private_file, store_path
from .notify import NotifyError
from .ownlog import _AUDIT, _OTHERS, _UNIX, _audited, _earlier, _has_journal, follow_logs, own_logs, own_notes

if TYPE_CHECKING:
    from .forward import Receiver
    from .logformat import LogFormat
    from .logstore import Alert
    from .notify import Notifier
    from .sigma import RuleFiles

__all__ = ["Collector", "Gathering", "syslog_event", "parse_port", "SYSLOG_PORT"]

#: The port syslog is taken on unless you say. The usual one, 514, needs administrator rights on macOS and Linux.
SYSLOG_PORT = 5514
_WAIT = 0.3
_MARGIN = 60                                                           # seconds of its own log that are asked for again, to be sure
_BATCH = 500
_LONGEST = 65_536
_MOST_WAITING = 20_000
_MOST_CONNECTIONS = 100
_MOST_A_SECOND, _AT_ONCE = 500, 10_000                                 # for each sender
_LINGER = 1.5
_LOOK_AGAIN = 60                                                       # seconds between looking whether the rules have changed
_IDLE = 600                                                            # seconds a connection can say nothing

Stop = Callable[[], bool]


@dataclass
class Gathering:
    """One of the places a :class:`Collector` gathers from: how many events were ``added`` and were there ``already``, when the ``last`` came, and
    what's ``wrong`` with it now, if anything is."""
    name: str
    added: int = 0
    already: int = 0
    last: _dt.datetime | None = None
    wrong: str = ""


def parse_port(text: str) -> tuple[str, int]:
    """Where to take what others send: ``5514``, ``192.168.1.10:5514`` or ``[fd00::1]:5514``. Without an address it's every one this computer has.

    :raises LogError: it can't be read
    """
    m = re.fullmatch(r"(?:(\[[0-9a-fA-F:.]+\]|[\d.]+):)?(\d{1,5})", text.strip())
    try:
        if m and 0 < int(m[2]) < 65_536:
            return (str(ipaddress.ip_address(m[1].strip("[]"))) if m[1] else ""), int(m[2])
    except ValueError:
        pass
    raise LogError(f"can't read {text!r} as a port", hint=f"{SYSLOG_PORT}, or with one of this computer's addresses: 192.168.1.10:{SYSLOG_PORT}")


# --------------------------------------------------------------- one syslog message
_BEFORE = re.compile(r"(<\d{1,3}>)?((?:[A-Z][a-z]{2} [ \d]?\d (?:\d{4} )?\d\d:\d\d:\d\d(?:\.\d+)?|\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d\S*)):? ")
_NAME = re.compile(r"([\w./-]{1,64})(?:\[(\d{1,10})\])?: ?(.*)$", re.S)


def syslog_event(text: str, sender: str, now: _dt.datetime | None = None, zone: _dt.tzinfo | None = None) -> Event:
    """What a device sent, as an event. Devices leave out their name, or the time, or have a clock that was never set, so what's missing is made good: the
    computer is ``sender``, and the time is when it came. A time more than a day off is kept as ``said_time``."""
    now = now or _dt.datetime.now().astimezone()
    text = text.strip("\0\r\n ")
    read = _Lines(zone, now.date())
    line = text
    if m := _BEFORE.match(line):
        first = line[m.end():].split(" ", 1)[0]
        year = re.sub(r"^([A-Z][a-z]{2} [ \d]?\d) \d{4} ", r"\1 ", m[2])               # some put the year in, or a part of a second
        when = re.sub(r"^([A-Z].*:\d\d)\.\d+$", r"\1", year)
        line = (m[1] or "") + when + (f" {sender} " if first.endswith(":") else " ") + line[m.end():]             # what's there isn't a computer but a program
    e = read.syslog(line)
    if e is None:
        m = re.match(r"<(\d{1,3})>(?:1 )?", text)
        said = text[m.end():] if m else text
        e = read.json(said) if said[:1] == "{" else None
        if e is None:
            e = Event(message=said, log="system log")
            if t := _BEFORE.match(said):
                e.message = said[t.end():]
            if n := _NAME.match(e.message):
                e.program, e.pid, e.message = n[1], int(n[2] or 0), n[3]
                _words(e)
        if m and int(m[1]) < 192:
            e.level = e.level or ("emerg", "alert", "crit", "error", "warn", "notice", "info", "debug")[int(m[1]) % 8]
            e.more["facility"] = int(m[1]) // 8
    if e.when is None or abs((e.when - now).total_seconds()) > 86_400:
        if e.when is not None:
            e.more["said_time"] = e.when.isoformat(sep=" ")
        e.when = now
    e.host = e.host or sender
    e.more["sender"] = sender
    e.raw = text
    return e


# --------------------------------------------------------------------- a file
class _Grown:
    """The lines of a file from where it was read to, and how far they go.

    LogFile holds an event back until it knows there's no more of it, and a None lets go of it. So when it asks for what comes after a None, it has given
    all there was before: ``safe`` is how far that is, and ``settled`` is called.

    :param old: where the file is now, if it's been put aside. Those that came after it are read too"""

    def __init__(self, path: Path, stop: Stop, at: int = 0, old: Path | None = None):
        self.path, self.stop = path, stop
        self.f = (old or path).open("rb")
        self.at = self.safe = min(at, os.fstat(self.f.fileno()).st_size)
        self.ident = _ident(self.f)
        self.settled: Callable[[], None] = lambda: None
        self.let_go = os.name == "nt"
        self.noticed = 0.0                                             # when a newer file was first seen in its place

    def where(self) -> dict[str, Any]:
        """How far the events that have been given go."""
        return {"at": self.safe, **self.ident}

    def _settle(self) -> None:
        self.safe = self.at
        if self.ident["long"] < 1024:                                  # it may be longer than when it was opened
            self.ident = _ident(self.f)
        self.settled()

    def lines(self, end: int | None = None) -> Iterator["str | None"]:
        """The lines to come, or only the whole ones before ``end``."""
        self.f.seek(self.at)
        rest, since = b"", 0
        while not self.stop():
            got = self.f.read(1 << 20 if end is None else max(0, min(1 << 20, end - self.at - len(rest))))
            if got:
                *lines, rest = (rest + got).split(b"\n")
                for n, line in enumerate(lines):
                    self.at += len(line) + 1
                    yield line.decode("utf-8", "replace")
                    since += 1
                    if end is None and since >= _BATCH and lines[n + 1:n + 2] and lines[n + 1][:1] not in (b" ", b"\t", b""):
                        yield None
                        self._settle()
                        since = 0
                if len(rest) > 1 << 20:                                # no end in sight
                    self.at += len(rest)
                    yield rest.decode("utf-8", "replace")
                    rest = b""
                continue
            yield None
            self._settle()
            since = 0
            if end is not None:
                return
            if self._next(len(rest)):
                if rest:                                               # its last line had no end, and won't have one now
                    yield rest.decode("utf-8", "replace")
                    yield None
                    rest = b""
                self.at = 0
                self.ident = _ident(self.f)
                self._settle()
                continue
            if self.let_go:
                self._let_go(len(rest))
            else:
                _time.sleep(_WAIT)
        yield None
        self._settle()

    def _let_go(self, rest: int) -> None:
        """Wait with the file closed. On Windows, a file that's open can't be given another name, so its program couldn't put it aside."""
        this = os.fstat(self.f.fileno())
        self.f.close()
        _time.sleep(_WAIT)
        for _ in range(20):
            try:
                near = [self.path, *(x for x, st in reversed(_put_aside(self.path)) if os.path.samestat(st, this))]
                for path in near:
                    f = path.open("rb")
                    if os.path.samestat(os.fstat(f.fileno()), this):
                        self.f = f
                        self.f.seek(self.at + rest)
                        return
                    f.close()
            except OSError:
                pass
            _time.sleep(0.1)
        raise LogError(f"{self.path.name} is gone")                    # it's looked for again in a while

    def _next(self, rest: int) -> bool:
        """Go on to the file that came after this one, if one has, or to the beginning if it's been emptied."""
        try:
            now = self.path.stat()
            this = os.fstat(self.f.fileno())                           # after the other: whatever was written before it was put aside is counted
            if os.path.samestat(now, this):
                self.noticed = 0.0
                if now.st_size >= self.at + rest:
                    return False
                self.f.seek(0)
                return True
            if this.st_size > self.at + rest:                          # something more was written to the old one
                return False
            near = _put_aside(self.path)
            at = next((n for n, (_, st) in enumerate(near) if os.path.samestat(st, this)), None)
            if at is not None:
                near = near[at + 1:]
            else:                                                      # it's been deleted already, or another has its name: what was written to later came after it
                near = [x for x in near if x[1].st_mtime_ns > this.st_mtime_ns]
            path, then = near[0] if near else (self.path, now)
            if path == self.path:
                self.noticed = self.noticed or _time.monotonic()
                if _time.monotonic() - self.noticed < _LINGER:         # a program can go on writing to the old one until it's told
                    return False
            new = path.open("rb")
        except OSError:
            return False                                               # between two files: it'll be there in a moment
        if not os.path.samestat(os.fstat(new.fileno()), then):         # they've just been given other names
            new.close()
            return False
        self.noticed = 0.0
        self.f.close()
        self.f = new
        return True

    def close(self) -> None:
        self.f.close()


def _ident(f: Any) -> dict[str, Any]:
    """What a file is known by, whatever it's called later: its number, and how it begins."""
    st = os.fstat(f.fileno())
    at = f.tell()
    f.seek(0)
    head = f.read(1024)
    f.seek(at)
    return {"file": [st.st_dev, st.st_ino], "long": len(head), "start": blake2b(head, digest_size=8).hexdigest() if head else ""}


def _begins(f: Any, place: dict[str, Any]) -> bool:
    st = os.fstat(f.fileno())
    if st.st_size < place["at"]:
        return False
    if not place["long"]:                                              # it was empty, so there's only its number to know it by
        return place["file"] == [st.st_dev, st.st_ino]
    f.seek(0)
    head = f.read(place["long"])
    return blake2b(head, digest_size=8).hexdigest() == place["start"]


def _same_file(path: Path, place: dict[str, Any]) -> bool:
    """Whether a file is the one that was read, with all that was read still in it."""
    try:
        with path.open("rb") as f:
            return _begins(f, place)
    except (OSError, KeyError, TypeError):
        return False


def _put_aside(path: Path) -> list[tuple[Path, os.stat_result]]:
    """The files that had a file's name before it, the oldest first: ``access.log.2``, ``access.log.1``."""
    ours = re.compile(rf"{re.escape(path.name)}[.-]\d[\d.-]*$|{re.escape(path.stem)}[._-]\d[\d._-]*{re.escape(path.suffix)}$")
    out = []
    for x in path.parent.iterdir():
        if ours.match(x.name):
            try:
                out.append((x, x.stat()))
            except OSError:
                pass
    return sorted(((x, st) for x, st in out if stat.S_ISREG(st.st_mode)), key=lambda x: x[1].st_mtime_ns)


# ------------------------------------------------------------------- the collector
class Collector:
    """Gathers events into the store until it's told to stop.

    :param store: the store's file (this account's own unless you say)
    :param files: files to read, and to go on reading as they grow
    :param own: whether to gather this computer's own log
    :param syslog: where to take syslog, over UDP and TCP: an address of this computer's ("" for all of them) and a port
    :param receive: where to take events that a :class:`~hearthglyph.bench.forward.Forwarder` on another computer sends, likewise
    :param allow: the networks those two are taken from (private addresses unless you say)
    :param where: keep only what fits a filter
    :param everything: on macOS, everything its log has
    :param zone: the time zone of times that don't say theirs
    :param problem: what's told when something can't be read, once for each thing
    :param formats: formats of your own to read the files with, as for :class:`~hearthglyph.bench.logs.LogFile`
    :param rules: the detection rules that watch what's gathered, as for :func:`~hearthglyph.bench.rulesets.load_rules`: ``()`` for hearthglyph's own and the published
        ones that were fetched, None for none. They're read again when they change
    :param at_least: leave out rules that are less serious than this
    :param alert: what's told of each new :class:`~hearthglyph.bench.logstore.Alert`. All of them are kept in the store
    :param notifier: what tells you of them: a :class:`~hearthglyph.bench.notify.Notifier`, which goes by how you've set that up. None for nothing
    :raises SigmaError: the rules can't be read
    """

    def __init__(self, store: "str | os.PathLike[str] | None" = None, files: Sequence["str | os.PathLike[str]"] = (), own: bool = True, syslog: Sequence[tuple[str, int]] = (), receive: Sequence[tuple[str, int]] = (),
                 allow: Sequence[Any] = (), where: str = "", everything: bool = False, zone: _dt.tzinfo | None = None, problem: Callable[[str], Any] = lambda words: None,
                 run: Runner = _run, system: str = "", formats: "Sequence[LogFormat] | None" = None,
                 rules: "Sequence[str | Path] | None" = None, at_least: str = "", alert: "Callable[[Alert], Any]" = lambda alert: None,
                 notifier: "Notifier | None" = None):
        self.formats = formats
        self.rules = None if rules is None else [*rules]
        self.at_least, self._alert, self.notifier = at_least, alert, notifier
        self.alerts = 0                                                # new ones
        self.watching = 0                                              # how many rules there are
        self._read: "RuleFiles | None" = None
        if self.rules is not None:
            from .rulesets import load_rules
            self._read = load_rules(self.rules)
        self.path = Path(store).expanduser() if store is not None else store_path()
        self.own, self.syslog, self.receive, self.allow, self.everything, self.zone = own, list(syslog), list(receive), [ipaddress.ip_network(x, strict=False) for x in allow], everything, zone
        self.fits = _fits(where)
        self.where = where
        self._problem, self._told = problem, OrderedDict()             # type: ignore[var-annotated]
        self._run, self._system = run, system or sys.platform
        self.notes: list[str] = own_notes(everything, self._system) if own else []
        self.files: list[Path] = []
        for x in files:
            path = Path(os.path.abspath(Path(x).expanduser()))
            if not path.is_file():
                raise LogError(f"{x} is a folder" if path.is_dir() else f"there's no file called {x}", hint="name the files in it that are to be gathered" if path.is_dir() else None)
            _earlier(path)                                             # says so if it's of a kind that can't be followed
            if path not in self.files:
                self.files.append(path)
        self._journal = True
        if own and self._system not in ("darwin", "win32"):
            self._journal, kept_back = _has_journal(run)
            if kept_back:
                self.notes.append(f"not read: {_OTHERS}")
            if _audited()[1]:
                self.notes.append(f"not read: {_audited()[1]}")
            if not self._journal:                                      # a computer's own log can be files too
                there = [Path(x) for x in (*_UNIX, _AUDIT) if os.path.isfile(x)]
                self.files += [x for x in there if x not in self.files and os.access(x, os.R_OK)]
                self.notes += [f"not read: {x}: it may need sudo" for x in there if not os.access(x, os.R_OK) and str(x) != _AUDIT]
                self.own = False
        self.gathering: list[Gathering] = []
        self._over = threading.Event()
        self._waiting: "deque[Event]" = deque()
        self._dropped: dict[str, int] = {}
        self._senders: "OrderedDict[str, tuple[float, float]]" = OrderedDict()
        self._lock = threading.Lock()
        self.receiver: "Receiver | None" = None
        self.senders: set[str] = set()                                 # the devices that have sent something
        self.refused: set[str] = set()                                 # and those it wasn't taken from
        self.failed: BaseException | None = None
        self._sockets: list[socket.socket] = []
        self._doors: list[threading.Thread] = []

    def tell(self, words: str) -> None:
        """Say what's wrong, unless it's been said in the last hour."""
        now = _time.monotonic()
        with self._lock:
            if now - self._told.get(words, -10_000) < 3600:
                return
            self._told[words] = now
            if len(self._told) > 1000:
                self._told.popitem(last=False)
        self._problem(words)

    def run(self, stop: Stop = lambda: False) -> None:
        """Gather until ``stop()`` says so.

        :raises LogError: there's nothing to gather, a port can't be used, or another collector is at work on the same store
        :raises StoreError: the store can't be written
        """
        with LogStore(self.path) as store:                             # it's there, and can be opened
            if self.rules is not None:
                from .alerts import _begin
                _begin(store)                                          # before anything is gathered, so that the rules see all of it
        alone = self._alone()
        threads: list[threading.Thread] = []
        try:
            work: list[tuple[Callable[[Gathering], None], Gathering]] = []
            if self.own:
                name = {"darwin": "this Mac", "win32": "this PC"}.get(self._system, "this computer")
                work.append((self._own, Gathering(name)))
            for path in self.files:
                work.append((lambda g, path=path: self._file(g, path), Gathering(path.name)))        # type: ignore[misc]
            if self.syslog:
                doors = [x for where in self.syslog for x in self._open(*where)]
                work.append((self._keep_syslog, Gathering("syslog")))
                self._doors = [threading.Thread(target=self._post if door.type == socket.SOCK_DGRAM else self._calls, args=(door,), daemon=True, name="syslog") for door in doors]
                threads += self._doors
            if self.receive:
                from .forward import Receiver
                others = Gathering("other computers")
                self.receiver = Receiver(self.path, lambda store, events, new, note=None: self._add(store, others, events, new, note), self._over.is_set, self.tell)
                threads += [threading.Thread(target=self._calls, args=(door, self._taking), daemon=True, name="receive")
                            for where in self.receive for door in self._open(*where, "events", (socket.SOCK_STREAM,))]
                self.gathering = [others]
            if not work and not self.receive:
                raise LogError("there's nothing here to gather", hint="name a file, or take syslog from other devices")
            self.gathering = [g for _, g in work] + self.gathering
            for do, g in work:
                threads.append(threading.Thread(target=self._kept_up, args=(do, g), daemon=True, name=f"gather {g.name}"))
            if self.rules is not None:
                threads.append(threading.Thread(target=self._kept_up, args=(self._watch, Gathering("the rules")), daemon=True, name="rules"))
                self._others = threads[:-1]
                if self.notifier is not None:
                    threads.append(threading.Thread(target=self._kept_up, args=(self._notify, Gathering("notifications")), daemon=True, name="notifications"))
            for t in threads:
                t.start()
            while not stop() and self.failed is None:
                _time.sleep(0.1)
        finally:
            self._over.set()
            for t in threads:
                if t.ident is not None:
                    t.join(6)
            for s in self._sockets:
                s.close()
            alone.close()
        if self.failed is not None:
            raise self.failed

    def _alone(self) -> Any:
        """Something only one collector can have at a time for each store. It's let go of when the program ends, however that is."""
        import sqlite3
        path = self.path.with_name(self.path.name + ".lock")
        if not path.exists():
            _private_file(path)
        db = sqlite3.connect(path, timeout=0.5, isolation_level=None, check_same_thread=False)
        try:
            db.execute("BEGIN EXCLUSIVE")
        except sqlite3.Error as e:
            db.close()
            if "locked" in str(e):
                raise LogError(f"another collector is already adding to {self.path}", hint="one is enough: name every file to it. If it starts by itself, logs --at-start says so, and --not-at-start stops it") from None
            raise StoreError(f"can't use {path}: {e}") from None
        return db

    def _kept_up(self, do: Callable[[Gathering], None], g: Gathering) -> None:
        """Do it, and if it goes wrong, try again after a while, and after a longer one the next time."""
        pause = 2.0
        while not self._over.is_set():
            began = _time.monotonic()
            try:
                do(g)
                if self._over.is_set():
                    return
                g.wrong = "it stopped"
            except StoreError as e:
                if "busy" not in (e.hint or ""):                       # a full disk, or a file that's gone: nothing can be kept
                    self.failed = e
                    return
                g.wrong = e.message
            except LogError as e:
                g.wrong = e.message + (f" ({e.hint})" if e.hint else "")
            except Exception as e:                                     # noqa: BLE001 - the others go on
                g.wrong = f"{type(e).__name__}: {e}"
            self.tell(g.wrong if g.name in g.wrong else f"{g.name}: {g.wrong}")
            if _time.monotonic() - began > 300:
                pause = 2.0
            self._over.wait(pause)
            pause = min(300.0, pause * 2)

    def _add(self, store: LogStore, g: Gathering, events: Iterable[Event], new: bool, note: tuple[str, Any] | None = None) -> None:
        got = store.add((e for e in events if self.fits(e)), new=new, note=note)
        with self._lock:
            g.added += got.added
            g.already += got.already
            if got.added:
                g.last = _dt.datetime.now().astimezone()

    # ---- the rules
    def _watch(self, g: Gathering) -> None:
        """Try the rules on what's been added to the store, whoever added it. Where they've got to is kept in the store too, with the alerts."""
        from .alerts import Watcher
        from .rulesets import load_rules, rules_stamp
        assert self.rules is not None
        with LogStore(self.path) as store:
            while True:
                stamp = rules_stamp(self.rules)
                rules, self._read = self._read or load_rules(self.rules), None
                watcher = Watcher(store, rules, self.at_least)
                for words in rules.problems:
                    self.tell(words)
                self.watching = len(watcher.detector.rules)
                looked = _time.monotonic()
                until = None
                while True:
                    new, many = watcher.step(back=until is None)
                    self.alerts += len(new)
                    for alert in new:
                        self._alert(alert)
                    for words in watcher.detector.given_up.values():
                        self.tell(words)
                    if self._over.is_set():
                        until = until or _time.monotonic() + 4         # what's gathered last is looked at too, if it doesn't take long. The rest waits for the next time
                        if _time.monotonic() > until or not many and not any(t.is_alive() for t in self._others):
                            return
                    if not many:
                        self._over.wait(_WAIT) if until is None else _time.sleep(0.02)
                        if until is None and _time.monotonic() - looked > _LOOK_AGAIN:
                            looked = _time.monotonic()
                            if rules_stamp(self.rules) != stamp:
                                break

    def _notify(self, g: Gathering) -> None:
        """Tell of new alerts. It has a thread of its own, as a message can take a while to go."""
        assert self.notifier is not None
        with LogStore(self.path) as store:
            while not self._over.wait(1.0):
                try:
                    for words in self.notifier.step(store):
                        self.tell(words)
                except NotifyError as e:                               # the settings can't be read
                    self.tell(e.message)
                    self._over.wait(30)

    # ---- this computer
    def _own(self, g: Gathering) -> None:
        """What there was since the last time, and what there is from now on. The first is asked for after the second has begun, so that nothing falls in between."""
        name = "gathered: this computer" + (", everything" if self.everything else "")
        with LogStore(self.path) as store:
            began = _dt.datetime.now().astimezone()
            before = store.noted(name)
            since = _dt.datetime.fromtimestamp(before, _dt.timezone.utc) if isinstance(before, (int, float)) else began - _dt.timedelta(hours=1 if self._system == "darwin" else 24)
            new: "deque[Event]" = deque()
            ended: list[BaseException | None] = []
            here = platform.node().partition(".")[0]                   # macOS leaves it out, and the store can have several computers' events
            over = threading.Event()

            def listen() -> None:
                try:
                    for e in follow_logs(everything=self.everything, zone=self.zone, stop=lambda: self._over.is_set() or over.is_set(), problem=self.tell, run=self._run, system=self._system):
                        while len(new) >= _MOST_WAITING and not over.is_set() and not self._over.is_set():
                            _time.sleep(0.05)
                        e.host = e.host or here
                        new.append(e)
                    ended.append(None)
                except Exception as e:                                 # noqa: BLE001 - raised below
                    ended.append(e)
            thread = threading.Thread(target=listen, daemon=True, name="this computer's log")
            thread.start()
            try:
                logs, _, _ = own_logs(since, None, self.everything, 10 ** 8, self._run, self._system)
                for log in logs:
                    def careful(log: LogFile = log) -> Iterator[Event]:
                        for e in log:
                            if self._over.is_set():
                                return
                            e.host = e.host or here
                            yield e
                    try:
                        self._add(store, g, careful(), False)
                    except StoreError:
                        raise
                    except LogError as e:
                        if not log.optional:
                            raise
                        self.tell(e.message)
                    if self._over.is_set():
                        return                                         # not all of it, so it's asked for again the next time
                g.wrong = ""
                store.note(name, began.timestamp() - _MARGIN)
                noted = _time.monotonic()
                while True:
                    done = bool(ended)                                 # asked first: what came before the end is there by then
                    some = [new.popleft() for _ in range(min(len(new), _BATCH))]
                    if some:
                        self._add(store, g, some, False)
                    elif done:
                        break
                    else:
                        _time.sleep(_WAIT)
                        if _time.monotonic() - noted > 10:
                            store.note(name, _time.time() - _MARGIN)
                            noted = _time.monotonic()
                if ended[0] is not None:
                    raise ended[0]
                store.note(name, _time.time() - _MARGIN)
            finally:
                over.set()
                thread.join(5)

    # ---- files
    def _file(self, g: Gathering, path: Path) -> None:
        name = f"gathered: {path}"
        with LogStore(self.path) as store:
            place = store.noted(name)
            old = None
            if isinstance(place, dict) and isinstance(place.get("at"), int):
                if not _same_file(path, place):
                    try:
                        old = next((x for x, _ in reversed(_put_aside(path)[-100:]) if _same_file(x, place)), None)
                    except OSError:
                        pass
                    if old is None:
                        if place["at"]:
                            self.tell(f"{path.name} was replaced while nothing was gathering: what was added to the old one after that isn't here")
                        place = None
            else:
                place = None
            try:
                grown = _Grown(path, self._over.is_set, place["at"] if place else 0, old)
            except OSError as e:
                raise LogError(f"can't read {path}: {e.strerror or e}", hint="it may need sudo" if isinstance(e, PermissionError) else None) from None
            try:
                g.wrong = ""
                like = _earlier(path) or (_earlier(old) if old else [])
                if place is not None and not _begins(grown.f, place):  # it's just been given another name
                    raise LogError(f"{path.name} was put aside just now")
                if (place is None or place.get("first")) and (size := os.fstat(grown.f.fileno()).st_size):         # the first time, all that's there, some of which may have been added by hand
                    store.note(name, {**grown.where(), "first": True})
                    self._add(store, g, LogFile(grown.lines(size), path.name, self.zone, like=like, formats=self.formats), False)
                    if self._over.is_set() and grown.safe < size:
                        return
                    store.note(name, grown.where())
                self._grow(store, g, name, grown, like)
            finally:
                grown.close()

    def _grow(self, store: LogStore, g: Gathering, name: str, grown: _Grown, like: list[str]) -> None:
        """Add what's added to a file. An event and how far the file has been read are written together, or neither is."""
        waiting: list[Event] = []
        written: dict[str, Any] = {}

        def settled() -> None:
            nonlocal written
            now = grown.where()
            if waiting or now != written:
                self._add(store, g, waiting, True, (name, now))
                waiting.clear()
                written = now
        grown.settled = settled
        try:
            for e in LogFile(grown.lines(), grown.path.name, self.zone, like=like, formats=self.formats):
                waiting.append(e)
        except OSError as e:
            raise LogError(f"can't read {grown.path}: {e.strerror or e}") from None

    # ---- syslog
    def _open(self, host: str, port: int, what: str = "syslog", kinds: Sequence[int] = (socket.SOCK_DGRAM, socket.SOCK_STREAM)) -> list[socket.socket]:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        out = []
        for kind in kinds:
            s = socket.socket(family, kind)
            self._sockets.append(s)
            try:
                if kind == socket.SOCK_STREAM and os.name == "posix":  # on Windows this would let another program have the port too
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if kind == socket.SOCK_DGRAM:
                    try:
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 21)
                    except OSError:
                        pass
                s.bind((host, port))
                if kind == socket.SOCK_STREAM:
                    s.listen(20)
            except OSError as e:
                hint = "ports under 1024 need administrator rights" if isinstance(e, PermissionError) else "another program may be using it" if "in use" in str(e).lower() else None
                raise LogError(f"can't take {what} on port {port}: {e.strerror or e}", hint=hint) from None
            s.settimeout(_WAIT)
            out.append(s)
        return out

    def _taken(self, address: str) -> bool:
        """Whether syslog is taken from an address."""
        try:
            a = ipaddress.ip_address(address.partition("%")[0])
        except ValueError:
            return False
        a = getattr(a, "ipv4_mapped", None) or a
        ok = any(a.version == n.version and a in n for n in self.allow) if self.allow else a.is_private or a.is_loopback or a.is_link_local
        if not ok:
            with self._lock:
                first = address not in self.refused and len(self.refused) < 1000
                if first:
                    self.refused.add(address)
            if first:
                self.tell(f"what {address} sends isn't taken: --allow {address} would take it")
        return ok

    def _came(self, data: bytes, sender: str) -> None:
        """Put a message in the queue, unless its sender or all of them together send more than can be taken."""
        text = data.decode("utf-8", "replace")
        if not text.strip("\0\r\n \t"):
            return
        now = _time.monotonic()
        with self._lock:
            left, at = self._senders.pop(sender, (float(_AT_ONCE), now))
            left = min(float(_AT_ONCE), left + (now - at) * _MOST_A_SECOND)
            ok = left >= 1 and len(self._waiting) < _MOST_WAITING
            self._senders[sender] = (left - 1 if ok else left, now)
            if len(self._senders) > 10_000:
                self._senders.popitem(last=False)
            if not ok:
                who = sender if sender in self._dropped or len(self._dropped) < 1000 else "others"
                self._dropped[who] = self._dropped.get(who, 0) + 1
                return
            if len(self.senders) < 10_000:
                self.senders.add(sender)
        self._waiting.append(syslog_event(text, sender, zone=self.zone))

    def _post(self, door: socket.socket) -> None:
        """Take what comes over UDP, a message at a time."""
        while not self._over.is_set():
            try:
                data, who = door.recvfrom(_LONGEST)
            except TimeoutError:
                continue
            except OSError:                                            # Windows says so here when something it sent wasn't taken
                if self._over.wait(0.05):
                    return
                continue
            if self._taken(who[0]):
                self._came(data, who[0])

    def _calls(self, door: socket.socket, serve: "Callable[[socket.socket, str], None] | None" = None) -> None:
        """Take connections over TCP."""
        lines: list[threading.Thread] = []
        while not self._over.is_set():
            try:
                line, who = door.accept()
            except TimeoutError:
                continue
            except OSError:
                if self._over.wait(0.05):
                    return
                continue
            lines = [t for t in lines if t.is_alive()]
            if not self._taken(who[0]) or len(lines) >= _MOST_CONNECTIONS:
                line.close()
                continue
            t = threading.Thread(target=serve or self._call, args=(line, who[0]), daemon=True, name="connection")
            lines.append(t)
            t.start()
        for t in lines:
            t.join(2)

    def _taking(self, line: socket.socket, address: str) -> None:
        """One connection from another computer's forwarder."""
        assert self.receiver is not None
        try:
            self.receiver.serve(line, address)
        except StoreError as e:
            if "busy" not in (e.hint or ""):
                self.failed = e
            else:
                self.tell(e.message)

    def _call(self, line: socket.socket, sender: str) -> None:
        """One connection: messages each on a line, or each with its length before it."""
        with line:
            line.settimeout(_WAIT)
            rest = b""
            last = _time.monotonic()
            while not self._over.is_set() and _time.monotonic() - last < _IDLE:
                try:
                    got = line.recv(_LONGEST)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not got:
                    break
                last = _time.monotonic()
                messages, rest = _apart(rest + got)
                for x in messages:
                    self._came(x, sender)
            if rest.strip():
                self._came(rest[:_LONGEST], sender)

    def _keep_syslog(self, g: Gathering) -> None:
        """Write what's come to the store, together."""
        with LogStore(self.path) as store:
            told = _time.monotonic()
            while True:
                over = self._over.is_set() and not any(t.is_alive() for t in self._doors)
                some = [self._waiting.popleft() for _ in range(min(len(self._waiting), 5000))]
                if self._dropped and (over or _time.monotonic() - told > 10):
                    told = _time.monotonic()
                    with self._lock:
                        dropped, self._dropped = self._dropped, {}
                    for sender, n in dropped.items():
                        words = f"{sender} sent more than can be taken: {n:,} of its messages were left out"
                        self._problem(words)
                        some.append(Event(_dt.datetime.now().astimezone(), "warn", "", sender, "hearthglyph", message=words, log="system log", more={"sender": sender, "left_out": n}, raw=words))
                if some:
                    self._add(store, g, some, True)
                    g.wrong = ""
                elif over:
                    return
                else:
                    _time.sleep(_WAIT)


def _apart(data: bytes) -> tuple[list[bytes], bytes]:
    """The messages in what's come over a connection, and the beginning of the next."""
    out = []
    while data:
        if m := re.match(rb"(\d{1,6}) (?=<)", data):
            long = min(int(m[1]), 1 << 20)
            if len(data) < m.end() + long:
                break
            out.append(data[m.end():m.end() + min(long, _LONGEST)])
            data = data[m.end() + long:].lstrip(b"\n")
            continue
        if re.fullmatch(rb"\d{1,6} ?", data):
            break
        end = data.find(b"\n")
        if end < 0:
            if len(data) <= _LONGEST:
                break
            end = _LONGEST
        out.append(data[:end][:_LONGEST])
        data = data[end:].lstrip(b"\n") if data[end:end + 1] == b"\n" else data[end:]
    return out, data
