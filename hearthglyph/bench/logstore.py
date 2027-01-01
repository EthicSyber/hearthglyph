"""Events kept, from logs of every kind, in one file: a sqlite database on this computer.

An event that's added again, because the same log was read twice, is only there once. A line that a log really has three times is there three
times. The store keeps as much as it's told to: a size, and a time if there's one. What's too old, or too much, is deleted, the oldest first,
and what's deleted is overwritten too.

Logs say a lot about people, so the file can be read by your account only.

::

    with LogStore() as store:
        added = store.add_logs(["/var/log/auth.log"])
        print(added.added, "new,", added.already, "there already")
        for e in store.events(since=parse_moment("1d")):
            print(e.when, e.what, e.message)
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import time as _time
import zlib
from collections import Counter, OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import blake2b
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Iterator, Sequence

from ..term.store import data_dir
from ..term.logs import compile_query, query_tree
from .logs import COLUMNS, Event, LogError, LogFile, Reading, _files_in, _fits
from .logsearch import ORDERS, OverTime, _plain, as_sql, over_time

if TYPE_CHECKING:
    from .logformat import LogFormat

__all__ = ["LogStore", "StoreError", "Added", "Alert", "Normal", "store_path", "parse_limits", "size_words", "age_words", "GIGABYTE"]

GIGABYTE = 10 ** 9
_KIND = 0x48474C47                                                     # tells our file from anybody else's
_VERSION = 2
_MOST_NAMES = 5000
_BATCH = 2000
_WAIT = 30                                                             # seconds to wait for another program that's writing
_ALIKE = 100_000                                                       # how many events are remembered, to count those that are the same
_SMALLEST = 10 ** 6
_MOST = (1 << 63) - 1
_COLUMNS = "time, level, what, host, program, user, address, port, message, pid, log, more, raw"
_TABLES = f"""
CREATE TABLE events (id INTEGER PRIMARY KEY, same BLOB NOT NULL UNIQUE, place INTEGER NOT NULL, added INTEGER NOT NULL, time INTEGER, level TEXT, what TEXT, host TEXT,
    program TEXT, user TEXT, address TEXT, port INTEGER, message TEXT, pid INTEGER, log TEXT, more TEXT, raw);
CREATE INDEX events_place ON events (place);
CREATE INDEX events_time ON events (time);
CREATE TABLE settings (name TEXT PRIMARY KEY, value);
CREATE TABLE names (name TEXT PRIMARY KEY);
INSERT INTO settings VALUES ('most_bytes', {2 * GIGABYTE}), ('most_seconds', NULL);
"""
_ALERTS = """
CREATE TABLE alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, same TEXT NOT NULL, rule TEXT NOT NULL, title TEXT NOT NULL, level TEXT NOT NULL, text TEXT, host TEXT, user TEXT, address TEXT,
    count INTEGER NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL, made INTEGER NOT NULL, changed INTEGER NOT NULL, about TEXT);
CREATE INDEX alerts_same ON alerts (same, last);
CREATE INDEX alerts_last ON alerts (last);
CREATE TABLE alert_events (alert INTEGER NOT NULL, event INTEGER NOT NULL, PRIMARY KEY (alert, event)) WITHOUT ROWID;
CREATE INDEX alert_events_event ON alert_events (event)
"""
_NORMAL = """
ALTER TABLE alerts ADD COLUMN done INTEGER;
ALTER TABLE alerts ADD COLUMN normal INTEGER;
CREATE TABLE normal_here (id INTEGER PRIMARY KEY AUTOINCREMENT, rule TEXT NOT NULL, title TEXT NOT NULL, filter TEXT NOT NULL, because TEXT NOT NULL, made INTEGER NOT NULL,
    times INTEGER NOT NULL DEFAULT 0, last INTEGER)
"""
_CASES = """
CREATE TABLE cases (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, made INTEGER NOT NULL, changed INTEGER NOT NULL, closed INTEGER, outcome TEXT NOT NULL);
CREATE TABLE case_things (id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER NOT NULL, kind TEXT NOT NULL, number INTEGER NOT NULL, added INTEGER NOT NULL, said TEXT NOT NULL);
CREATE INDEX case_things_case ON case_things (case_id, kind, number)
"""
_MOST_ALERTS = 50_000
_LEVELS = ("informational", "low", "medium", "high", "critical")
_MOST_BEHIND = 200                                                     # events that an alert keeps hold of: the latest
_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)
_MICROSECOND = _dt.timedelta(microseconds=1)


class StoreError(LogError):
    """The store can't be opened, read or written."""


def store_path() -> Path:
    """Where the store is, unless you say: ``logs.db`` in the folder for hearthglyph's data."""
    return data_dir("hearthglyph", create=False) / "logs.db"


# --------------------------------------------------------------------- limits
_UNITS = {"KB": 10 ** 3, "MB": 10 ** 6, "GB": 10 ** 9, "TB": 10 ** 12}
_TIMES = {"h": 3600, "d": 86400, "w": 604800, "y": 31_536_000}


def parse_limits(text: str) -> tuple[int | None, int | None]:
    """How much to keep and for how long, as ``(bytes, seconds)``: ``"90d"``, ``"2GB"``, or ``"90d,2GB"``. What isn't said is None, and ``forever``
    is 0 seconds.

    :raises StoreError: it can't be read
    """
    size = age = None
    for part in text.split(","):
        t = part.strip()
        if m := re.fullmatch(r"(\d{1,9}(?:\.\d{1,3})?) ?([KMGT]B)", t, re.I):
            new, old = int(float(m[1]) * _UNITS[m[2].upper()]), size
            size = new
        elif m := re.fullmatch(r"(\d{1,6}) ?([hdwy])", t, re.I):
            new, old = int(m[1]) * _TIMES[m[2].lower()], age
            age = new
            if not new:
                raise StoreError("0 would keep nothing", hint="to empty the store, delete its file")
        elif t.lower() == "forever":
            old, age = age, 0
        else:
            raise StoreError(f"can't read {part.strip()!r} as how much to keep", hint="a time such as 12h, 90d, 8w, 1y or forever, a size such as 500MB or 2GB, or both: 90d,2GB")
        if old is not None:
            raise StoreError(f"{text!r} says it twice", hint="one time and one size: 90d,2GB")
    if size is not None and size < _SMALLEST:
        raise StoreError("a store needs 1MB or more")
    return size, age


def size_words(n: int) -> str:
    """``1.5 MB``."""
    for unit in ("TB", "GB", "MB", "KB"):
        if n >= _UNITS[unit]:
            return f"{n / _UNITS[unit]:.1f}".removesuffix(".0") + f" {unit}"
    return f"{n} bytes"


def age_words(seconds: int) -> str:
    """``90 days``."""
    for unit, one in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= unit and seconds % unit == 0:
            return f"{seconds // unit:,} {one}{'s' * (seconds != unit)}"
    return f"{seconds:,} second{'s' * (seconds != 1)}"


# --------------------------------------------------------------- one event as a row
def _ticks(t: _dt.datetime) -> int:
    return (t - _EPOCH) // _MICROSECOND


def _moment(ticks: int | None) -> _dt.datetime | None:
    if ticks is None:
        return None
    t = _EPOCH + ticks * _MICROSECOND
    try:
        return t.astimezone()
    except (OSError, OverflowError, ValueError):                       # too long ago for this system
        return t


def _text(s: str) -> str:
    """Words that a database takes and can look in to the end: half a letter, which JSON can have, is shown as a mark, and so is a nought."""
    if "\0" in s:
        s = s.replace("\0", "\u2400")
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", "replace").decode("utf-8")


def _whole(n: int) -> int:
    return n if -_MOST <= n <= _MOST else 0


def _packed(raw: str) -> str | bytes:
    """The log's own words, squeezed if they're long."""
    if len(raw) < 200:
        try:
            raw.encode("utf-8")
            return raw
        except UnicodeEncodeError:
            pass
    return zlib.compress(raw.encode("utf-8", "surrogatepass"), 6)


def _unpacked(raw: Any) -> str:
    return zlib.decompress(raw).decode("utf-8", "surrogatepass") if isinstance(raw, bytes) else raw or ""


def _which(e: Event) -> bytes:
    """What makes an event that one and no other. The same event can be written in several ways, so where a log has better than words, that's it."""
    when = _ticks(e.when) if e.when is not None else ""
    if e.log.startswith("Windows ") and e.more.get("record"):
        parts = ("Windows", e.host, e.log, e.more["record"], when)
    elif e.log in ("macOS log", "systemd journal"):
        parts = (e.log, when, e.program, e.pid, e.message)
    else:
        parts = (when, e.raw or e.message)
    return blake2b("\0".join(map(str, parts)).encode("utf-8", "surrogatepass"), digest_size=16).digest()


_NOTE = "INSERT OR REPLACE INTO settings VALUES (?, ?)"


def _private_file(path: Path) -> None:
    """An empty file that only this account can read, before anything's in it."""
    folders = []
    above = path.absolute().parent
    while not above.exists() and above != above.parent:
        folders.append(above)
        above = above.parent
    try:
        for folder in reversed(folders):
            folder.mkdir(exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    except FileExistsError:
        return                                                     # somebody else just did
    except OSError as e:
        raise StoreError(f"can't make {path}: {e.strerror or e}") from None
    try:
        if hasattr(os, "geteuid") and os.geteuid() == 0:           # with sudo, in somebody's own folder: it's theirs, or they couldn't read it later
            owner = above.stat()
            if owner.st_uid:
                os.fchown(fd, owner.st_uid, owner.st_gid)
                for folder in folders:
                    os.chown(folder, owner.st_uid, owner.st_gid, follow_symlinks=False)
    except OSError:
        pass
    finally:
        os.close(fd)


@dataclass
class Added:
    """What came of adding events: how many were ``read`` and fitted, how many of those were ``added``, were there ``already``, or were ``too_old``
    to keep, and how many were ``removed`` because the store was full or they had become too old. ``files``, ``problems`` and ``notes`` are as in
    :class:`~hearthglyph.bench.logs.Reading`."""
    read: int = 0
    added: int = 0
    already: int = 0
    too_old: int = 0
    removed: int = 0
    files: list[LogFile] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def unread(self) -> int:
        """How many lines fitted no kind of log. They're kept as they were written."""
        return sum(f.unread for f in self.files)


@dataclass
class Alert:
    """Something a rule found as events were gathered. ``rule`` is the rule's name, and ``about`` what it says of itself: its ``id``, ``author``, ``description``... The same thing found again is
    the same alert, with a higher ``count`` of events, and a later ``last``. ``host``, ``user`` and ``address`` are what its events have in common, as far as that goes. ``text`` is what was
    counted, for a rule over several events, and ``message`` what the latest event says, if it's still kept. ``number`` is its number in the store.

    ``done`` says that you've looked at it, and nothing has been added to it since. ``normal`` is the number of the :class:`Normal` that covers it, or 0. ``key`` is what tells its rule from
    others, and ``changed`` when something was last added."""
    number: int
    rule: str
    level: str
    count: int
    first: _dt.datetime
    last: _dt.datetime
    made: _dt.datetime
    host: str = ""
    user: str = ""
    address: str = ""
    text: str = ""
    message: str = ""
    about: dict[str, Any] = field(default_factory=dict)
    done: bool = False
    normal: int = 0
    key: str = ""
    changed: _dt.datetime = _EPOCH

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        out = {k: v for k, v in self.__dict__.items() if v or k in ("count", "done")}
        out.update({k: getattr(self, k).isoformat() for k in ("first", "last", "made", "changed")})
        return out


@dataclass
class Normal:
    """Something a rule finds that's normal here, so that it raises no alert: what the rule called ``rule`` finds, if every event in it fits ``filter`` (an empty one is anything at all).
    ``because`` is your reason. ``times`` is how often that has kept an alert back, and ``last`` when it last did. ``number`` is its number in the store, and ``key`` tells the
    rule from others."""
    number: int
    rule: str
    filter: str
    because: str
    made: _dt.datetime
    times: int = 0
    last: "_dt.datetime | None" = None
    key: str = ""

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        return {**self.__dict__, "made": self.made.isoformat(), "last": self.last.isoformat() if self.last else None}

    @property
    def text(self) -> str:
        """In a line: the rule, and what has to fit."""
        return f"{self.rule}, when {self.filter}" if self.filter else f"{self.rule}, always"


class LogStore:
    """The store, opened. It's made if it isn't there. Several programs can have it open at once.

    :param path: its file (:func:`store_path` unless you say)
    :param create: make it if it isn't there
    :raises StoreError: it can't be opened, or the file is something else
    """

    def __init__(self, path: "str | os.PathLike[str] | None" = None, create: bool = True):
        try:
            import sqlite3
        except ImportError:                                            # some Pythons are built without it
            raise StoreError("this Python has no sqlite, which the store is kept in") from None
        self._error = sqlite3.Error
        self._known: set[str] = set()                                  # names of fields that are surely written down
        self.path = Path(path).expanduser() if path is not None else store_path()
        if self.path.is_dir():
            raise StoreError(f"{self.path} is a folder", hint="name a file")
        if not self.path.exists():
            if not create:
                raise StoreError(f"there's no store at {self.path} yet", hint="hearthglyph logs FILE --store makes it")
            _private_file(self.path)
        try:
            self._db = sqlite3.connect(self.path, timeout=_WAIT, isolation_level=None)
        except sqlite3.Error as e:
            raise StoreError(f"can't open {self.path}: {e}") from None
        try:
            self._prepare()
        except BaseException:
            self._db.close()
            raise

    def _prepare(self) -> None:
        until = _time.monotonic() + _WAIT
        while True:
            try:
                return self._set_up()
            except self._error as e:                                   # not everything here waits for another program by itself
                if "locked" not in str(e) or _time.monotonic() > until:
                    raise self._failed(e) from None
                _time.sleep(0.05)

    def _look(self) -> int:
        """The version of the store that's here, or 0 for an empty file."""
        kind, version, tables = self._db.execute("SELECT (SELECT application_id FROM pragma_application_id), (SELECT user_version FROM pragma_user_version), "
                                                 "(SELECT count(*) FROM sqlite_master)").fetchone()
        if kind != _KIND and (kind or version or tables):
            raise StoreError(f"{self.path} is a database of something else", hint="name another file")
        if version > _VERSION:
            raise StoreError(f"{self.path} was made by a newer hearthglyph", hint="pip install --upgrade hearthglyph")
        return version

    def _set_up(self) -> None:
        db = self._db
        version = self._look()
        if os.name == "posix" and self.path.stat().st_mode & 0o077:
            try:
                self.path.chmod(0o600)
            except OSError:                                            # another account's, that this one may read
                pass
        db.execute("PRAGMA secure_delete = ON")
        if not version:
            db.execute("PRAGMA auto_vacuum = INCREMENTAL")             # only before there's anything in it
            db.execute("BEGIN IMMEDIATE")
            try:
                if not self._look():                                   # nobody else has, while this waited
                    for statement in _TABLES.split(";\n"):
                        db.execute(statement)
                    db.execute(f"PRAGMA application_id = {_KIND}")
                    db.execute(f"PRAGMA user_version = {_VERSION}")
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        elif version < 2:
            self._from_the_first()
        there = "SELECT count(*) FROM sqlite_master WHERE name = ?"
        for name, statements in (("alert_events_event", _ALERTS), ("normal_here", _NORMAL), ("case_things_case", _CASES)):            # an older hearthglyph can go on using a store that has them
            if self._one(there, (name,)):
                continue
            try:
                db.execute("BEGIN IMMEDIATE")
            except self._error as e:
                if "readonly" in str(e):                               # another account's: its events can still be read
                    return
                raise
            try:
                if not self._one(there, (name,)):
                    for statement in statements.split(";\n"):
                        db.execute(statement)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")

    def _from_the_first(self) -> None:
        """Bring a store of the first version up to date: it didn't have the fields' names in a list."""
        db = self._db
        db.execute("BEGIN IMMEDIATE")
        try:
            if self._look() < 2:
                db.execute("CREATE TABLE names (name TEXT PRIMARY KEY)")
                names: dict[str, None] = {}
                for (more,) in db.execute("SELECT more FROM events WHERE more IS NOT NULL"):
                    names.update(dict.fromkeys(json.loads(more)))
                db.executemany("INSERT OR IGNORE INTO names VALUES (?)", [(_text(x),) for x in list(names)[:_MOST_NAMES]])
                db.execute("PRAGMA user_version = 2")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    def _failed(self, e: BaseException) -> StoreError:
        words = str(e)
        if "not a database" in words:
            return StoreError(f"{self.path} isn't a store: it's some other kind of file", hint="name another file")
        if "readonly" in words or "unable to open" in words:
            return StoreError(f"can't write to {self.path}", hint="it may be another account's")
        if "malformed" in words:
            return StoreError(f"{self.path} is damaged", hint="delete it, or put it out of the way, to start again")
        return StoreError(f"{self.path}: {words}", hint="another program has kept it busy" if "locked" in words else None)

    @contextmanager
    def _writing(self) -> Iterator[None]:
        """Everything that's written inside is, or nothing is."""
        try:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        except self._error as e:
            raise self._failed(e) from None

    def _one(self, sql: str, values: Sequence[Any] = ()) -> Any:
        row = self._db.execute(sql, values).fetchone()
        return row[0] if row else None

    def __enter__(self) -> "LogStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close it."""
        self._db.close()

    # ---- what it keeps
    @property
    def limits(self) -> tuple[int, int]:
        """The most it keeps, in bytes, and for how long, in seconds: 0 is for ever."""
        try:
            got = dict(self._db.execute("SELECT name, value FROM settings"))
        except self._error as e:
            raise self._failed(e) from None
        return got.get("most_bytes") or 2 * GIGABYTE, got.get("most_seconds") or 0

    def set_limits(self, size: int | None = None, age: int | None = None) -> int:
        """Say how much it keeps and for how long, from now on. What's over that is deleted at once.

        :param size: the most bytes (None leaves it as it is)
        :param age: the most seconds (None leaves it as it is, 0 is for ever)
        :returns: how many events were deleted
        """
        if size is not None and size < _SMALLEST:
            raise StoreError("a store needs 1MB or more")
        try:
            for name, value in (("most_bytes", size), ("most_seconds", age)):
                if value is not None:
                    self._db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))
        except self._error as e:
            raise self._failed(e) from None
        return self.tidy()

    @property
    def size(self) -> int:
        """How many bytes of the file have something in them."""
        try:
            return (self._one("PRAGMA page_count") - self._one("PRAGMA freelist_count")) * self._one("PRAGMA page_size")
        except self._error as e:
            raise self._failed(e) from None

    def __len__(self) -> int:
        try:
            return self._one("SELECT count(*) FROM events")
        except self._error as e:
            raise self._failed(e) from None

    @property
    def span(self) -> tuple[_dt.datetime | None, _dt.datetime | None]:
        """When its first event was, and its last."""
        try:
            first, last = self._db.execute("SELECT min(time), max(time) FROM events").fetchone()
        except self._error as e:
            raise self._failed(e) from None
        return _moment(first), _moment(last)

    @property
    def summary(self) -> str:
        """What it has and what it keeps, in a line."""
        n, (first, last), (size, age) = len(self), self.span, self.limits
        out = f"the store has {n:,} event{'s' * (n != 1)}"
        if first is not None and last is not None:
            out += f" from {first:%Y-%m-%d} to {last:%Y-%m-%d}"
        return out + f", {size_words(self.size)}. It keeps up to {size_words(size)}" + (f", for {age_words(age)}" if age else "")

    def tidy(self) -> int:
        """Delete what's too old or too much, the oldest first, and give back the room.

        :returns: how many events were deleted
        """
        most, age = self.limits
        gone = 0
        try:
            if age:
                oldest = int((_time.time() - age) * 1e6)
                if self._one("SELECT min(place) FROM events") is not None and self._one("SELECT min(place) FROM events") < oldest:
                    self._keep_count()
                    gone += self._db.execute("DELETE FROM events WHERE place < ?", (oldest,)).rowcount
                self._drop_alerts("last < ?", oldest)
            if (many := self._one("SELECT count(*) FROM alerts")) > _MOST_ALERTS:
                self._drop_alerts("id IN (SELECT id FROM alerts ORDER BY last LIMIT ?)", many - _MOST_ALERTS * 9 // 10)
            while (size := self.size) > most:
                n = self._one("SELECT count(*) FROM events")
                if n < 2:                                              # the newest stays, so that no number is used twice
                    break
                few = min(n - 1, max(1, int(n * (1 - 0.95 * most / size))))               # a little more than is needed, so that it isn't at it all the time
                gone += self._db.execute("DELETE FROM events WHERE id IN (SELECT id FROM events WHERE id < (SELECT max(id) FROM events) ORDER BY place, id LIMIT ?)", (few,)).rowcount
            if gone:
                self._db.executescript("PRAGMA incremental_vacuum")    # with execute, Python 3.11 gives back one page and stops
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except self._error as e:
            raise self._failed(e) from None
        return gone

    def _drop_from_cases(self, numbers: set[int]) -> None:
        """Take events out of every case, and alerts that were about nothing else."""
        for n, kind, number, said in self._db.execute("SELECT id, kind, number, said FROM case_things WHERE kind IN ('alert', 'event')").fetchall():
            if kind == "event":
                left = said if number not in numbers else ""
            else:
                got = json.loads(said)
                events = [x for x in got["events"] if x[-1] not in numbers]
                left = said if len(events) == len(got["events"]) else json.dumps({**got, "events": events}) if events else ""
            if left != said:
                self._db.execute("UPDATE case_things SET said = ? WHERE id = ?" if left else "DELETE FROM case_things WHERE ? = '' AND id = ?", (left, n))

    def _drop_alerts(self, where: str, value: int) -> None:
        self._db.execute(f"DELETE FROM alert_events WHERE alert IN (SELECT id FROM alerts WHERE {where})", (value,))
        self._db.execute(f"DELETE FROM alerts WHERE {where}", (value,))

    def _keep_count(self) -> None:
        """Write down the highest number there has been, before the event that has it may be deleted: no number is used twice."""
        self._db.execute("INSERT OR REPLACE INTO settings SELECT 'highest', max(coalesce((SELECT max(id) FROM events), 0), coalesce((SELECT value FROM settings WHERE name = 'highest'), 0))")

    @property
    def newest(self) -> int:
        """The number of the event that was added last, 0 if there never was one."""
        try:
            return self._one("SELECT max(coalesce((SELECT max(id) FROM events), 0), coalesce((SELECT value FROM settings WHERE name = 'highest'), 0))")
        except self._error as e:
            raise self._failed(e) from None

    @property
    def names(self) -> list[str]:
        """The fields its events have had, for a filter."""
        try:
            return [*COLUMNS, *(x for (x,) in self._db.execute("SELECT name FROM names ORDER BY rowid") if x not in COLUMNS)]
        except self._error as e:
            raise self._failed(e) from None

    # ---- adding
    def add(self, events: Iterable[Event], new: bool = False, note: tuple[str, Any] | None = None) -> Added:
        """Add events, each once. What's added is there even if a later one fails.

        :param events: from one log, in its order: that tells a line that's there twice from one that's been read twice
        :param new: they've only just happened, so none of them can be there already
        :param note: a name and what to keep under it for :meth:`noted`, written together with the last of the events, or neither is
        """
        out = Added()
        age = self.limits[1]
        oldest = int((_time.time() - age) * 1e6) if age else None
        seen: OrderedDict[bytes, int] = OrderedDict()
        last: int | None = None
        rows: list[tuple[Any, ...]] = []
        names: dict[str, None] = {}
        for e in events:
            out.read += 1
            now = _time.time_ns() // 1000
            when = _ticks(e.when) if e.when is not None else None
            last = min(when, now) if when is not None else last        # one without a time stays by the one before it. A clock that's ahead doesn't keep one longer
            place = last if last is not None else now
            if oldest is not None and place < oldest:
                out.too_old += 1
                continue
            same = _which(e)
            turn = seen.pop(same, 0)
            seen[same] = turn + 1
            if len(seen) > _ALIKE:
                seen.popitem(last=False)
            if e.more and len(names) < _MOST_NAMES:
                names.update(dict.fromkeys(e.more))
            rows.append((same + turn.to_bytes(4, "big"), place, now, when, e.level or None, *(_text(x) or None for x in (e.what, e.host, e.program, e.user, e.address)), _whole(e.port) or None,
                         _text(e.message), _whole(e.pid) or None, _text(e.log) or None, json.dumps(e.more, default=str) if e.more else None, _packed(e.raw)))
            if len(rows) >= _BATCH:
                self._write(rows, names, out, new)
                rows.clear()
        self._write(rows, names, out, new, note)
        return out

    def note(self, name: str, value: Any) -> None:
        """Keep a value in the store, by name: anything JSON has."""
        try:
            self._db.execute(_NOTE, ("note: " + name, json.dumps(value)))
        except self._error as e:
            raise self._failed(e) from None

    def noted(self, name: str) -> Any:
        """A value that :meth:`note` or :meth:`add` kept, or None."""
        try:
            got = self._one("SELECT value FROM settings WHERE name = ?", ("note: " + name,))
        except self._error as e:
            raise self._failed(e) from None
        return json.loads(got) if isinstance(got, str) else None

    def _write(self, rows: list[tuple[Any, ...]], names: Iterable[str], out: Added, new: bool, note: tuple[str, Any] | None = None) -> None:
        if not rows:
            if note is not None:
                self.note(*note)
            return
        put = f"INSERT OR IGNORE INTO events (same, place, added, {_COLUMNS}) VALUES ({', '.join('?' * 16)})"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                highest = self._one("SELECT value FROM settings WHERE name = 'highest'") or 0
                spare = highest > (self._one("SELECT max(id) FROM events") or 0)
                if spare:                                              # the last ones were deleted, and their numbers would be used again: one that stands in for them prevents it
                    self._db.execute("INSERT INTO events (id, same, place, added) VALUES (?, ?, 0, 0)", (highest, b"spare"))
                if new:
                    for row in rows:
                        same = row[0][:16]
                        there = self._one("SELECT max(same) FROM events WHERE same BETWEEN ? AND ?", (same + bytes(4), same + b"\xff" * 4))
                        turn = int.from_bytes(there[16:], "big") + 1 if there else 0
                        self._db.execute(put, (same + turn.to_bytes(4, "big"), *row[1:]))
                    n = len(rows)
                else:
                    n = self._db.executemany(put, rows).rowcount
                if spare:
                    self._db.execute("DELETE FROM events WHERE id = ?", (highest,))
                more = [(_text(x),) for x in names if x not in self._known]
                if more and self._one("SELECT count(*) FROM names") < _MOST_NAMES:
                    self._db.executemany("INSERT OR IGNORE INTO names VALUES (?)", more)
                if note is not None:
                    self._db.execute(_NOTE, ("note: " + note[0], json.dumps(note[1])))
                self._db.execute("COMMIT")
                self._known.update(names)
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        except self._error as e:
            raise self._failed(e) from None
        out.added += n
        out.already += len(rows) - n
        out.removed += self.tidy()

    def add_logs(self, paths: Sequence["str | os.PathLike[str] | LogFile"], where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None,
                 zone: _dt.tzinfo | None = None, formats: "Sequence[LogFormat] | None" = None) -> Added:
        """Add what's in files, in folders of them, or in logs that are open.

        :param paths: as for :func:`~hearthglyph.bench.logs.read_logs`, and so are the rest, ``formats`` too
        :raises LogError: a file that's named can't be read. In a folder it's a problem, and the rest are added
        :raises QueryError: the filter can't be read
        """
        fits = _fits(where)
        out = Added()

        def wanted(log: LogFile) -> Iterator[Event]:
            for e in log:
                if (since is not None or until is not None) and (e.when is None or since is not None and e.when < since or until is not None and e.when >= until):
                    continue
                if fits(e):
                    yield e
        for log, named in _files_in(paths, zone, out.problems, formats):
            stopped = None

            def careful(log: LogFile = log) -> Iterator[Event]:
                nonlocal stopped
                try:
                    yield from wanted(log)
                except StoreError:
                    raise
                except LogError as e:                                  # what came before it is still added
                    stopped = e
            got = self.add(careful())
            for name in ("read", "added", "already", "too_old", "removed"):
                setattr(out, name, getattr(out, name) + getattr(got, name))
            if stopped is not None:
                if named and not log.count:
                    raise stopped
                out.problems.append(stopped.message)
                if not log.count:
                    continue
            if log.damaged:
                out.problems.append(log.trouble)
            out.files.append(log)
        return out

    def notes(self, begins: str) -> dict[str, Any]:
        """The values kept under every name that begins with something, by the rest of the name."""
        begins = "note: " + begins
        try:
            got = self._db.execute("SELECT name, value FROM settings WHERE substr(name, 1, ?) = ? ORDER BY name", (len(begins), begins)).fetchall()
        except self._error as e:
            raise self._failed(e) from None
        return {name[len(begins):]: json.loads(value) for name, value in got if isinstance(value, str)}

    # ---- alerts
    def alerts(self, since: _dt.datetime | None = None, until: _dt.datetime | None = None, at_least: str = "", normal: bool = False) -> list[Alert]:
        """What rules found as events were gathered, the latest first.

        :param since: only those that something was added to from then on
        :param until: only those that began before then
        :param at_least: leave out those that are less serious than this: one of ``informational low medium high critical``
        :param normal: give those that are normal here too
        """
        sql, values = "1" if normal else "normal IS NULL", []          # type: ignore[var-annotated]
        for t, test in ((since, "last >= ?"), (until, "first < ?")):
            if t is not None:
                sql += f" AND {test}"
                values.append(_ticks(t.astimezone()))
        if at_least:
            sql += " AND level IN (" + ", ".join(f"'{x}'" for x in _LEVELS[_LEVELS.index(at_least):]) + ")"
        return self._alerts(sql, values)

    def _alerts(self, sql: str, values: Sequence[Any]) -> list[Alert]:
        try:
            got = self._db.execute("SELECT id, title, level, count, first, last, made, host, user, address, text, about, done >= changed, normal, rule, changed, (SELECT message FROM events WHERE id = "
                                   f"(SELECT max(event) FROM alert_events WHERE alert = alerts.id)) FROM alerts WHERE {sql} ORDER BY last DESC, id DESC", values).fetchall()
        except self._error as e:
            raise self._failed(e) from None
        return [Alert(n, title, level, count, *(_moment(t) or _EPOCH for t in (first, last, made)), host or "", user or "", address or "", text or "", message or "", json.loads(about) if about else {},
                      bool(done), normal or 0, rule, _moment(changed) or _EPOCH)
                for n, title, level, count, first, last, made, host, user, address, text, about, done, normal, rule, changed, message in got]

    def alert(self, number: int) -> Alert:
        """One alert, by its number.

        :raises StoreError: there's none with that number
        """
        got = self._alerts("id = ?", (number,))
        if not got:
            raise StoreError(f"there's no alert {number}", hint="hearthglyph detect --alerts lists them")
        return got[0]

    @property
    def alerts_stamp(self) -> object:
        """Something that's different once an alert has been added, changed or deleted, or something has become normal here or no longer is."""
        try:
            return self._db.execute("SELECT count(*), max(id), max(changed), count(normal), count(done), sum(done) / 1e6, (SELECT count(*) || ' ' || max(id) FROM normal_here) FROM alerts").fetchone()
        except self._error as e:
            raise self._failed(e) from None

    def set_done(self, alerts: Iterable[Alert], done: bool = True) -> None:
        """Write down that you've looked at alerts, or that you haven't. One that something is added to later isn't done any more, and neither is one that something has been added to
        since it was read."""
        with self._writing():
            self._db.executemany("UPDATE alerts SET done = ? WHERE id = ?", [(_ticks(a.changed) if done else None, a.number) for a in alerts])

    def normals(self) -> list[Normal]:
        """What's normal here, in the order it was said."""
        try:
            got = self._db.execute("SELECT id, title, filter, because, made, times, last, rule FROM normal_here ORDER BY id").fetchall()
        except self._error as e:
            raise self._failed(e) from None
        return [Normal(n, title, where, because, _moment(made) or _EPOCH, times, _moment(last), rule) for n, title, where, because, made, times, last, rule in got]

    def add_normal(self, alert: Alert, where: str = "", because: str = "") -> tuple[Normal, int]:
        """Say that something is normal here: what an alert's rule finds raises no alert from now on, if every event in it fits a filter. The alerts there are that fit are put away with it.

        :param where: the filter, as for :meth:`events`. An empty one fits everything that the rule finds
        :returns: what was written down, and how many alerts were put away
        :raises QueryError: the filter can't be read
        """
        fits = _fits(where)
        now = _ticks(_dt.datetime.now(_dt.timezone.utc))
        with self._writing():
            number = self._db.execute("INSERT INTO normal_here (rule, title, filter, because, made) VALUES (?, ?, ?, ?, ?)", (alert.key, alert.rule, where.strip(), _text(because.strip()), now)).lastrowid
            fit = [a.number for a in self._alerts("rule = ? AND normal IS NULL", (alert.key,))
                   if all(map(fits, self.alert_events(a.number) or [Event(a.last, host=a.host, user=a.user, address=a.address)]))]
            self._db.executemany("UPDATE alerts SET normal = ? WHERE id = ?", [(number, n) for n in fit])
        return next(x for x in self.normals() if x.number == number), len(fit)

    def remove_normal(self, number: int) -> int:
        """Take back that something is normal here. The alerts that were put away with it are there again, but what raised none since isn't.

        :returns: how many alerts are there again
        :raises StoreError: there's none with that number
        """
        with self._writing():
            gone = self._db.execute("DELETE FROM normal_here WHERE id = ?", (number,)).rowcount
            back = self._db.execute("UPDATE alerts SET normal = NULL WHERE normal = ?", (number,)).rowcount
        if not gone:
            raise StoreError(f"nothing that's normal here has the number {number}", hint="hearthglyph detect --normal lists it")
        return back

    def alert_events(self, number: int) -> list[Event]:
        """The events behind an alert that are still kept, in order of time: the latest 200 if there were more.

        :param number: the alert's
        """
        return [*map(self._event, self._rows(_COLUMNS + ", id", "id IN (SELECT event FROM alert_events WHERE alert = ?)", (number,), "ORDER BY place, id"))]

    # ---- in the order they were added
    def after(self, number: int, most: int) -> Iterator[Event]:
        """The events that were added after the one with that number, in that order."""
        return map(self._event, self._rows(_COLUMNS + ", id", "id > ?", (number,), f"ORDER BY id LIMIT {int(most)}"))

    def _in_order(self, sql: str, values: Sequence[Any], most: int) -> Iterator[Event]:
        """The last events that fit, in order of time."""
        numbers = [n for (n,) in self._rows("id", sql, values, f"ORDER BY place DESC, id DESC LIMIT {int(most)}")]
        for n in reversed(numbers):
            yield from map(self._event, self._rows(_COLUMNS + ", id", "id = ?", (n,)))

    def count_after(self, number: int) -> int:
        """How many events were added after the one with that number."""
        return next(self._rows("count(*)", "id > ?", (number,)))[0]

    def remove_sent(self, number: int, age: int) -> int:
        """Delete events up to a number that were added more than ``age`` seconds ago. The newest stays, so that no number is used twice.

        :returns: how many were deleted
        """
        try:
            gone = self._db.execute("DELETE FROM events WHERE id <= ? AND added <= ? AND id < (SELECT max(id) FROM events)", (number, int((_time.time() - age) * 1e6))).rowcount
            if gone:
                self._db.executescript("PRAGMA incremental_vacuum")
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except self._error as e:
            raise self._failed(e) from None
        return gone

    def remove(self, where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None) -> int:
        """Delete the events that :meth:`events` would give, for good, and the alerts that were about nothing else. The copies of them in cases go too.

        :returns: how many were deleted
        :raises QueryError: the filter can't be read, or names a field that no event has
        """
        sql, values, fits = self._narrow(where, since, until)
        numbers = [(x[0],) for x in self._rows("id", sql, values)] if fits is None else [(e.number,) for e in self.events(since, until, where)]
        if not numbers:
            return 0
        with self._writing():
            self._keep_count()
            some = {x for (n,) in numbers for (x,) in self._db.execute("SELECT alert FROM alert_events WHERE event = ?", (n,))}
            gone = self._db.executemany("DELETE FROM events WHERE id = ?", numbers).rowcount
            for x in some:                                             # an alert about nothing but what's deleted goes with it
                if not self._one("SELECT count(*) FROM alert_events WHERE alert = ? AND event IN (SELECT id FROM events)", (x,)):
                    self._drop_alerts("id = ?", x)
            self._drop_from_cases({n for (n,) in numbers})
        try:
            self._db.executescript("PRAGMA incremental_vacuum")
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except self._error as e:
            raise self._failed(e) from None
        return gone

    # ---- searching
    def _narrow(self, where: str, since: _dt.datetime | None, until: _dt.datetime | None) -> tuple[str, list[Any], Any]:
        """SQL that lets through what fits, its values, and what each event must still be tried with (None if there's no need)."""
        names = self.names if where.strip() else None
        if names is not None and len(names) >= _MOST_NAMES:            # there may be more that aren't in the list
            names = None
        sql, values, exact = as_sql(query_tree(where, names, ORDERS))
        if len(values) > 900 or len(sql) > 50_000:                     # more than some databases take
            sql, values, exact = "1", [], False
        for t, how in ((since, ">="), (until, "<")):
            if t is not None:
                sql += f" AND time {how} ?"
                values.append(_ticks(t.astimezone()))
        return sql, values, None if exact else compile_query(where, names, ORDERS)

    def _rows(self, columns: str, sql: str, values: Sequence[Any], after: str = "") -> Iterator[tuple[Any, ...]]:
        try:
            yield from self._db.execute(f"SELECT {columns} FROM events WHERE {sql} {after}", values)
        except self._error as e:
            raise self._failed(e) from None

    def _event(self, row: tuple[Any, ...]) -> Event:
        when, level, what, host, program, user, address, port, message, pid, log, more, raw, number = row
        try:
            return Event(_moment(when), level or "", what or "", host or "", program or "", user or "", address or "", port or 0, message or "", pid or 0, log or "",
                         json.loads(more) if more else {}, _unpacked(raw), number)
        except (ValueError, zlib.error) as e:
            raise StoreError(f"{self.path} is damaged: {e}") from None

    def events(self, since: _dt.datetime | None = None, until: _dt.datetime | None = None, where: str = "", newest: bool = False) -> Iterator[Event]:
        """Its events in order of time, each as it was when it was added.

        :param since: only those from then on (those without a time are left out)
        :param until: only those before then
        :param where: only those that fit a filter. The whole store is searched, however large it is
        :param newest: begin with the last
        :raises QueryError: the filter can't be read, or names a field that no event has
        """
        sql, values, fits = self._narrow(where, since, until)

        def go() -> Iterator[Event]:
            for row in self._rows(_COLUMNS + ", id", sql, values, "ORDER BY place DESC, id DESC" if newest else "ORDER BY place, id"):
                e = self._event(row)
                if fits is None or fits(e.row()):
                    yield e
        return go()

    def around(self, event: Event, most: int = 100, host: bool = True) -> list[Event]:
        """What happened just before an event of the store's and just after it, in order of time, with the event itself.

        :param event: one that came from this store
        :param most: how many to give before it, and after it
        :param host: only those of the same computer
        """
        place = next(self._rows("place", "id = ?", (event.number,)), (None,))[0]
        if place is None:                                              # it's been deleted since
            return [event]
        same, values = ("AND host IS ?", [_text(event.host) or None]) if host else ("", [])
        before, after = (list(self._rows(_COLUMNS + ", id", f"place {how}= ? AND (place {how} ? OR id {how} ?) {same}", (place, place, event.number, *values),
                                         f"ORDER BY place {order}, id {order} LIMIT {int(most)}")) for how, order in (("<", "DESC"), (">", "ASC")))
        return [*map(self._event, reversed(before)), event, *map(self._event, after)]

    def count(self, where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None) -> int:
        """How many of its events fit."""
        sql, values, fits = self._narrow(where, since, until)
        if fits is None:
            return next(self._rows("count(*)", sql, values))[0]
        return sum(1 for _ in self.events(since, until, where))

    def parts(self, fields: Sequence[str], where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None) -> Iterator[tuple[tuple[Any, ...], _dt.datetime | None]]:
        """Some fields of each event that fits, and when it was."""
        sql, values, fits = self._narrow(where, since, until)
        if fits is None and all(f in COLUMNS and f != "time" for f in fields):
            for when, *row in self._rows(", ".join(("time", *fields)), sql, values):
                yield tuple(row), _moment(when)
            return
        for e in self.events(since, until, where):
            got = e.row()
            yield tuple(_plain(got.get(f)) for f in fields), e.when

    def count_by(self, fields: Sequence[str], where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None) -> "Counter[tuple[Any, ...]]":
        """How many of its events have each value of a field, or of several together: see :func:`~hearthglyph.bench.logsearch.count_by`."""
        return Counter(x for x, _ in self.parts(fields, where, since, until))

    def over_time(self, where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None, step: int = 0, most: int = 48) -> OverTime:
        """How many of its events there were in each stretch of time: see :func:`~hearthglyph.bench.logsearch.over_time`."""
        return over_time((t for _, t in self.parts((), where, since, until)), step, most)

    def read(self, where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None, most: int = 200_000) -> Reading:
        """Its events that fit, as :func:`~hearthglyph.bench.logs.read_logs` gives them: the last ``most``."""
        log = LogFile([], "the store")
        out = Reading(files=[log], names=self.names)
        for e in self.events(since, until, where, newest=True):
            if len(out.events) >= most:
                out.left_out = self.count(where, since, until) - most
                break
            out.events.append(e)
        out.events.reverse()
        out.read = log.count = len(self)
        out.notes.append(self.summary)
        return out
