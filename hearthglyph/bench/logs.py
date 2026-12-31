"""Logs of every kind read into the same fields: when, which computer, how serious, what happened, who, and from where.

It tells these apart by itself, line by line:

- system logs of Linux and macOS (syslog, old and new), with the kernel's firewall lines
- the systemd journal, as ``journalctl -o json`` prints it
- the macOS log, as ``log show`` prints it, in any of its styles
- Windows event logs, saved as .evtx or as XML, from Event Viewer or ``wevtutil qe Security /f:xml``
- web servers: access logs, the error logs of nginx and Apache, and IIS
- Linux's audit log, with the records of one event put together
- JSON, one object to a line or a list of them, and ``key=value``
- the log of Windows Firewall, and what pf hands to ``pflog0``
- a program's own log, where each line starts with the time
- a log in a format of your own (:mod:`hearthglyph.bench.logformat`)

Nothing is dropped quietly: a line that fits none of them is an event with only a message, and it's counted. ``raw`` has the original words.

::

    got = read_logs(["/var/log/auth.log"], where="what = sign-in-failed", since=parse_moment("1d"))
    for e in got.events:
        print(e.when, e.user, e.address)
"""
from __future__ import annotations

import bz2
import csv
import datetime as _dt
import gzip
import io
import ipaddress
import json
import lzma
import os
import re
import xml.etree.ElementTree as _xml
import zlib
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, Callable, Iterable, Iterator, Sequence

from ..errors import HearthglyphException
from ..term.logs import FORMATS, compile_query, parse_time, query_tree
from .auditlog import AuditEvent, _Joined, _summed, read_record
from .evtx import EVTX_START, EvtxError, read_evtx
from .firewall import FirewallError, _spreadsheet_safe
from .fwlog import LogEntry, _kernel, _reader
from .fwlog import parse_log as _parse_firewall

if TYPE_CHECKING:
    from .logformat import LogFormat

__all__ = ["Event", "LogFile", "Reading", "LogError", "read_logs", "parse_moment", "parse_zone", "events_csv", "one_line", "LEVELS", "WHAT", "COLUMNS"]


class LogError(HearthglyphException):
    """A log can't be read."""


#: How serious an event is, least first, with the other names logs have for each.
LEVELS: dict[str, int] = {"debug": 0, "trace": 0, "verbose": 0, "info": 1, "information": 1, "notice": 2, "warn": 3, "warning": 3, "error": 4, "err": 4,
                          "crit": 5, "critical": 5, "fatal": 5, "alert": 6, "emerg": 7, "emergency": 7, "panic": 7}
_LEVEL = ("debug", "info", "notice", "warn", "error", "crit", "alert", "emerg")

#: What can have happened, as ``Event.what`` has it, in plain words. An event that's none of these has no ``what``.
WHAT: dict[str, str] = {
    "sign-in": "somebody signed in",
    "sign-in-failed": "somebody couldn't sign in",
    "unknown-user": "somebody tried a name that isn't there",
    "sign-out": "somebody signed out",
    "admin": "somebody used administrator rights",
    "admin-refused": "somebody was refused administrator rights",
    "admin-tried": "sudo was run, and the log doesn't say who by, what for, or whether it was let through",
    "password-accepted": "a password was accepted, and the log doesn't say whose or what for",
    "password-refused": "a password was refused, and the log doesn't say whose or what for",
    "account-added": "an account was made",
    "account-removed": "an account was removed",
    "account-changed": "an account, or the groups it's in, was changed",
    "account-locked": "an account was locked after too many tries",
    "password-changed": "a password was changed, or somebody tried to",
    "service-added": "a service was installed",
    "service-started": "a service started",
    "service-stopped": "a service stopped",
    "service-failed": "a service failed",
    "task-added": "a scheduled task was made",
    "task-run": "a scheduled task ran",
    "program-started": "a program started",
    "program-crashed": "a program crashed",
    "out-of-memory": "the system ran out of memory and stopped a program",
    "computer-started": "the computer started",
    "computer-stopped": "the computer was shut down",
    "malware-found": "harmful software was found",
    "log-cleared": "a log was cleared",
    "time-changed": "the clock was changed",
    "allowed": "the firewall let something through",
    "blocked": "something was stopped, by the firewall or a ban",
    "request": "a web request",
    "request-refused": "a web request that wasn't allowed (401 or 403)",
    "request-failed": "a web request the server failed on (500 and up)",
}

#: The fields every event has, in the order they're shown. ``Event.more`` has whatever else a log said.
COLUMNS = ("time", "level", "what", "host", "program", "user", "address", "port", "message", "pid", "log")


@dataclass(slots=True)
class Event:
    """One thing that happened. An empty field means the log didn't say.

    ``when`` is in this computer's time zone. ``level`` is one of ``debug info notice warn error crit alert emerg``, and ``what`` one of
    :data:`WHAT`, or a word that a format of your own has for it. ``user`` is who it's about, and ``address`` and ``port`` are the other end's: where somebody came from. ``log`` is the kind
    of log it was in, ``more`` has the fields that have no place of their own, and ``raw`` the original words. ``number`` is its number in the
    store it came from, 0 if it isn't from one."""
    when: _dt.datetime | None = None
    level: str = ""
    what: str = ""
    host: str = ""
    program: str = ""
    user: str = ""
    address: str = ""
    port: int = 0
    message: str = ""
    pid: int = 0
    log: str = ""
    more: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    number: int = field(default=0, compare=False, repr=False)

    def __str__(self) -> str:
        return self.raw or self.message

    def row(self) -> dict[str, Any]:
        """It as a row to filter: every field by name, those of ``more`` too, and None for what the log didn't say."""
        out = {k: v for k, v in self.more.items() if k not in COLUMNS}
        out.update(time=self.when, level=self.level or None, what=self.what or None, host=self.host or None, program=self.program or None, user=self.user or None,
                   address=self.address or None, port=self.port or None, message=self.message, pid=self.pid or None, log=self.log or None)
        return out

    def to_dict(self) -> dict[str, Any]:
        """What's known, ready for JSON."""
        out: dict[str, Any] = {"time": self.when.isoformat()} if self.when else {}
        out.update((k, v) for k in COLUMNS[1:] if (v := getattr(self, k)))
        if self.more:
            out["more"] = dict(self.more)
        out["raw"] = self.raw
        return out


# ---------------------------------------------------------------------- times
def parse_zone(text: str) -> _dt.tzinfo:
    """A time zone: ``utc``, ``+02:00``, or a name such as ``Europe/London``.

    :raises LogError: there's no such zone
    """
    t = text.strip()
    if t.lower() in ("utc", "z", "gmt"):
        return _dt.timezone.utc
    m = re.fullmatch(r"([+-])(\d\d?):?(\d\d)?", t)
    if m and int(m[2]) < 24 and int(m[3] or 0) < 60:
        ahead = _dt.timedelta(hours=int(m[2]), minutes=int(m[3] or 0))
        return _dt.timezone(ahead if m[1] == "+" else -ahead)
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(t)
    except Exception:                                                  # noqa: BLE001 - unknown, badly written, or no list of zones (Windows)
        raise LogError(f"there's no time zone called {text!r}", hint="utc, an offset such as +02:00, or a name such as Europe/London where the system knows them") from None


def _here(t: _dt.datetime, zone: _dt.tzinfo | None) -> _dt.datetime:
    """A time in this computer's zone. One that doesn't say its zone is in ``zone``, or in this computer's."""
    try:
        return (t.replace(tzinfo=zone) if t.tzinfo is None and zone is not None else t).astimezone()
    except (OSError, OverflowError, ValueError):                       # too long ago for this system
        return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def parse_moment(text: str, now: _dt.datetime | None = None, end: bool = False) -> _dt.datetime:
    """A moment as people write it: ``30m``, ``2h``, ``7d`` or ``1w`` ago, ``today``, ``yesterday``, ``10:30`` today, ``2026-12-30``, or
    ``2026-12-30 10:30``.

    :param end: give the end of a day that's named, not its beginning
    :raises LogError: it can't be read
    """
    now = (now or _dt.datetime.now()).astimezone()
    t = text.strip().lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)?) ?([smhdw])", t)
    try:
        if m:
            return now - _dt.timedelta(seconds=float(m[1]) * _UNITS[m[2]])
        if t == "now":
            return now
        day = {"today": now.date(), "yesterday": now.date() - _dt.timedelta(1)}.get(t)
        if day is None and re.fullmatch(r"\d{4}-\d\d-\d\d", t):
            day = _dt.date.fromisoformat(t)
        if day is not None:
            return _dt.datetime.combine(day + _dt.timedelta(1) if end else day, _dt.time()).astimezone()
        m = re.fullmatch(r"(\d\d?):(\d\d)(?::(\d\d))?", t)
        if m:
            return _dt.datetime.combine(now.date(), _dt.time(int(m[1]), int(m[2]), int(m[3] or 0))).astimezone()
        got = parse_time(text)
        if got is not None:
            return got.astimezone()
    except (ValueError, OverflowError, OSError):
        pass
    raise LogError(f"can't read {text!r} as a time", hint='30m, 2h, 7d, today, yesterday, 10:30, 2026-12-30 or "2026-12-30 10:30"')


_ISO = r"\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?: ?(?:Z|UTC|GMT|[+-]\d\d(?::?\d\d)?)(?![\w:]))?"
_OLD = r"[A-Z][a-z]{2} [ \d]?\d \d\d:\d\d:\d\d"
_MONTHS = {m: n for n, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def _iso(text: str) -> _dt.datetime | None:
    """A time as programs write it, with ``/`` for ``-``, a comma for the point, or a short zone."""
    t = text[:10].replace("/", "-") + text[10:].replace(",", ".")
    t = re.sub(r" ?(?:UTC|GMT)$", "Z", t)
    if len(t) > 19:
        t = re.sub(r" ([+-]\d\d)", r"\1", t)
        t = re.sub(r"([+-]\d\d)$", r"\1:00", t)
    return parse_time(t)


def _yearless(text: str, newest: _dt.date) -> _dt.datetime | None:
    """``Oct 11 22:14:15``: the last time it was that, up to ``newest``."""
    month = _MONTHS.get(text[:3])
    if month is None:
        return None
    limit = newest + _dt.timedelta(1)
    for year in range(limit.year, limit.year - 9, -1):                 # up to nine, for the 29th of February
        try:
            t = _dt.datetime(year, month, int(text[4:6]), int(text[7:9]), int(text[10:12]), min(59, int(text[13:15])))
        except ValueError:
            continue
        if t.date() <= limit:
            return t
    return None


# ----------------------------------------------------------- what the words mean
def _address(text: Any) -> str:
    """An address without what's around it, or "" if it isn't one."""
    t = str(text or "").strip().strip("[]").partition("%")[0]
    try:
        a = ipaddress.ip_address(t)
    except ValueError:
        return ""
    return str(getattr(a, "ipv4_mapped", None) or a)


def _whole(text: Any) -> int:
    try:
        return int(str(text), 16 if str(text)[:2].lower() == "0x" else 10)
    except ValueError:
        return 0


_HERE = r"from (\S+) port (\d+)"
# A name can be anything somebody types, " from 192.0.2.1 port 22" included, so these are held to the line's end: the last one is the real one
_SSH: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(p), what) for p, what in (
    (rf"Accepted (?P<method>\S+) for (?P<user>.*) {_HERE}(?: ssh2)?(?:: \S+ \S+)?$", "sign-in"),
    (rf"Failed (?P<method>\S+) for (?:invalid user )?(?P<user>.*) {_HERE}(?: ssh2)?(?:: \S+ \S+)?$", "sign-in-failed"),
    (rf"Invalid user (?P<user>.*) {_HERE}$", "unknown-user"),
    (r"Disconnected from user (?P<user>.*) (\S+) port (\d+)$", "sign-out"),
    (rf"(?:error: )?maximum authentication attempts exceeded for (?:invalid user )?(?P<user>.*) {_HERE}(?: ssh2)?(?: \[preauth\])?$", ""),
    (r"(?:Connection (?:closed|reset) by|Disconnected from|Disconnecting) (?:authenticating |invalid )user (?P<user>.*) (\S+) port (\d+)(?:: .*)?(?: \[preauth\])?$", ""),
    (r"(?:Connection (?:closed|reset) by|Received disconnect from|Connection from|Disconnected from) (?P<user>)(\S+) port (\d+)\b.*$", ""),
))
_AT_THE_SCREEN = {"login", "gdm-password", "gdm-fingerprint", "gdm-autologin", "lightdm", "sddm", "kde", "xdm", "cockpit", "vsftpd"}
_SUDO = re.compile(r"\s*(?P<user>\S+) : (?:(?P<why>[^;=]*?) ; )?(?:HOST=\S+ ; )?(?:TTY=(?P<tty>\S+) ; )?(?:CHROOT=\S+ ; )?PWD=(?P<folder>.*?) ; USER=(?P<as>\S+)(?: ; (?:GROUP|ENV|TSID)=\S+)* ; COMMAND=(?P<command>.*)$")
_ACCOUNTS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(p), what) for p, what in (
    (r"new user: name=(?P<user>[^,\s]+)", "account-added"), (r"delete user '(?P<user>[^']+)'", "account-removed"),
    (r"(?:add|delete) '(?P<user>[^']+)' (?:to|from) (?:shadow )?group '(?P<group>[^']+)'", "account-changed"), (r"change user '(?P<user>[^']+)'", "account-changed"),
    (r"lock user '(?P<user>[^']+)' password", "account-changed"), (r"password (?:for '|changed for )(?P<user>[^'\s]+)", "password-changed"),
))


def _words(e: Event) -> None:
    """Work out what a system log's message says. Only a message in a program's own words counts, so that nobody can put one in by its name."""
    name, text = e.program, e.message
    if name in ("sshd", "sshd-session", "sshd-auth"):
        for pattern, what in _SSH:
            if m := pattern.match(text):
                where, port = m.group(m.lastindex - 1 if m.lastindex else 0), m.group(m.lastindex or 0)
                e.what, e.user, e.address, e.port = what, m["user"], _address(where), _whole(port)
                if not e.address:
                    e.more["from"] = where
                if "method" in pattern.groupindex:
                    e.more["method"] = m["method"]
                return
    elif name == "sudo" and (m := _SUDO.match(text)):
        e.user, e.what = m["user"], "admin-refused" if m["why"] else "admin"
        e.more.update({"as": m["as"], "command": m["command"], "folder": m["folder"]})
        if m["tty"]:
            e.more["terminal"] = m["tty"]
        if m["why"]:
            e.more["why"] = m["why"]
        return
    elif name in ("su", "su-l") and (m := re.match(r"(FAILED SU )?\(to (\S+)\) (\S+) on (\S+)", text)):
        e.user, e.what = m[3], "admin-refused" if m[1] else "admin"
        e.more.update({"as": m[2], "terminal": m[4]})
        return
    elif name in ("useradd", "userdel", "usermod", "groupmems", "gpasswd", "chpasswd", "passwd", "adduser", "deluser"):
        for pattern, what in _ACCOUNTS:
            if m := pattern.search(text):
                e.what, e.user = what, m["user"]
                if "group" in pattern.groupindex:
                    e.more["group"] = m["group"]
                return
    elif name in ("CRON", "cron", "crond", "CROND"):
        if m := re.match(r"\((\S+)\) CMD \((.*)\)$", text):
            e.what, e.user = "task-run", m[1]
            e.more["command"] = m[2].strip()
        return
    elif name in ("systemd", "init"):
        for pattern, what in ((r"Started (.+?)\.?$", "service-started"), (r"Stopped (.+?)\.?$", "service-stopped"),
                              (r"Failed to start (.+?)\.?$|(\S+): Failed with result", "service-failed"), (r"systemd [\d.]+\S* running in system mode", "computer-started")):
            if m := re.match(pattern, text):
                e.what = what
                if m.re.groups:
                    e.more["service"] = next(x for x in m.groups() if x)
                return
        return
    elif name == "kernel":
        _from_the_kernel(e)
        return
    elif name == "systemd-coredump" and (m := re.match(r"Process (\d+) \((.*?)\) of user (\d+) .*dumped core", text)):
        e.what = "program-crashed"
        e.more["crashed"] = m[2]
        return
    elif name.startswith("fail2ban") and (m := re.search(r"NOTICE\s+\[([^\]]{1,99})\] (?:Restore )?Ban (\S+)", text)):
        e.what, e.address = "blocked", _address(m[2])
        e.more["rule"] = m[1]
        return
    elif name == "sessionlogoutd" and "logout is complete" in text:
        e.what = "sign-out"
        return
    elif name == "screensharingd" and (m := re.match(r"Authentication: (SUCCEEDED|FAILED) :: User Name: (.*?) :: Viewer Address: (\S+)", text)):
        e.what, e.user, e.address = "sign-in" if m[1] == "SUCCEEDED" else "sign-in-failed", m[2], _address(m[3])
        e.more["method"] = "screen sharing"
        return
    if m := re.match(r"pam_\w+\(([\w.-]+):(\w+)\): (.*)", text):
        service, _part, said = m.groups()
        if "authentication failure" in said and (got := dict(re.findall(r"\b(\w{1,32})=(\S*)", said))):
            e.user, e.address = got.get("user", "") or got.get("ruser", ""), _address(got.get("rhost"))
            if service not in ("sshd", "sudo", "su", "su-l"):          # those say so in words of their own
                e.what = "sign-in-failed"
        elif x := re.match(r"session (opened|closed) for user ([^\s(]+)", said):
            e.user = x[2]
            if service in _AT_THE_SCREEN:
                e.what = "sign-in" if x[1] == "opened" else "sign-out"
        elif x := re.match(r"password changed for (\S+)", said):
            e.user, e.what = x[1], "password-changed"


def _from_the_kernel(e: Event) -> None:
    text = e.message
    if " OUT=" in text and "IN=" in text:
        got = _kernel(text, _dt.date.today())
        if got is not None:
            _firewall(e, got)
    elif re.match(r"(?:\[ *[\d.]+\] )?Linux version \d", text):
        e.what = "computer-started"
    elif "ut of memory" in text and (m := re.search(r"Killed process (\d+) \(([^)]{0,99})\)", text)):
        e.what = "out-of-memory"
        e.more["crashed"] = m[2]
    elif m := re.match(r"(?:\[ *[\d.]+\] )?(.+?)\[(\d+)\]:? (?:segfault at|trap |general protection)", text):
        e.what = "program-crashed"
        e.more["crashed"] = m[1]


def _firewall(e: Event, x: LogEntry) -> None:
    """What a firewall's log said. The other end is where it came from, or where it was going if it was on its way out."""
    e.what = {"allow": "allowed", "block": "blocked", "refuse": "blocked"}.get(x.verdict, "")
    out = x.direction == "out"
    e.address, e.port = (x.destination, x.dport) if out else (x.source, x.sport)
    e.more.update({k: v for k, v in (("direction", x.direction), ("protocol", x.proto), ("source", x.source), ("source_port", x.sport), ("destination", x.destination),
                                     ("destination_port", x.dport), ("interface", x.interface), ("rule", x.rule)) if v})


def _request(e: Event, status: Any) -> None:
    n = _whole(status)
    e.what = "request-failed" if n >= 500 else "request-refused" if n in (401, 403) else "request"
    if not e.level and n >= 500:
        e.level = "error"


# ------------------------------------------------------------- a line of each kind
class _Lines:
    """What reads a line. It keeps what earlier lines said: which column is which, and the zone and the day to go by."""

    def __init__(self, zone: _dt.tzinfo | None, newest: _dt.date | None) -> None:
        self.zone, self._newest = zone, newest
        self.columns: list[str] = []
        self.hosts: set[str] = set()                                   # computers that system log lines were surely from
        self.windows: Callable[[str], LogEntry | None] | None = None
        self.programs: "OrderedDict[int, tuple[str, str]]" = OrderedDict()              # those the audit log said were started
        self.kinds: dict[str, Callable[[str], Event | None]] = {
            "JSON": self.json, "Windows Firewall": self.w3c, "audit log": self.audit, "macOS log": self.mac, "system log": self.syslog, "web server": self.combined, "nginx errors": self.nginx,
            "Apache errors": self.apache, "pf": self.pf, "program's log": self.program, "key=value": self.logfmt}

    @property
    def newest(self) -> _dt.date:
        return self._newest or _dt.date.today()                        # asked each time: a log can be followed into a new year

    def at(self, t: _dt.datetime | None) -> _dt.datetime | None:
        return None if t is None else _here(t, self.zone)

    # ---- system logs
    _SYSLOG = re.compile(rf"(?:<(\d{{1,3}})>)?({_OLD}|\d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\d\S*|\d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d[+-]\d\d(?:\d\d)?) (\S+) (.*)", re.S)
    _TAG = re.compile(r"([^\s:\[(][^:\[]{0,80}?)(?:\[(\d+)\])?(?: \(([^)]*)\))?(?: <(\w+)>)?: ?(.*)$", re.S)
    _NEW = re.compile(r"<(\d{1,3})>1 (\S+) (\S+) (\S+) (\S+) (\S+) (-|(?:\[(?:[^\]\\]|\\.)*\])+) ?(.*)$", re.S)

    _FULL = re.compile(r"[A-Z][a-z]{2} (\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)(?:\.\d+)? (UTC|[A-Z]{2,5}|[+-]\d\d(?:\d\d)?) ")

    def syslog(self, line: str) -> Event | None:
        if line[4:5] == "2" and (m := self._FULL.match(line)):         # journalctl -o short-full. Letters such as CET aren't one zone, so they're taken for this log's
            line = f"{m[1]}T{m[2]}{'Z' if m[3] == 'UTC' else '' if m[3].isalpha() else m[3]} {line[m.end():]}"
        if line[:1] == "<" and (m := self._NEW.match(line)):
            pri, when, host, app, pid, msgid, data, text = m.groups()
            e = Event(self.at(_iso(when)) if when != "-" else None, "", "", *("" if x == "-" else x for x in (host, app)), message=text.removeprefix("\ufeff"), pid=_whole(pid))
            if msgid != "-":
                e.more["msgid"] = msgid
            for name, value in re.findall(r'([^\s="\]\[]{1,64})="((?:[^"\\]|\\.)*)"', data):
                e.more[name] = re.sub(r'\\(["\\\]])', r"\1", value)
        else:
            m = self._SYSLOG.match(line)
            if not m or m[3].strip("[]:").lower() in LEVELS:           # "10:00:00 INFO server: ..." is a program's log: INFO isn't a computer
                return None
            pri, when, host, text = m.groups()
            t = _yearless(when, self.newest) if when[0].isalpha() else _iso(when)
            tag = self._TAG.match(text)
            if t is None:
                return None
            if when[0].isdigit():                                      # "...Z Starting server: ..." looks the same, so it takes a number, or a name that's known
                if not tag or not (tag[2] or host in self.hosts or tag[1] in ("kernel", "sudo", "su", "systemd", "CRON")):
                    return None
                self.hosts.add(host)
            e = Event(self.at(t), host=host, message=text)
            if tag:
                e.program, e.pid, e.message = tag[1], _whole(tag[2] or 0), tag[5].lstrip()
                if tag[3]:
                    e.more["part"] = tag[3]
                e.level = _level(tag[4])
        if pri and int(pri) < 192:
            e.level = _LEVEL[7 - int(pri) % 8]
            e.more["facility"] = int(pri) // 8
        e.log = "system log"
        _words(e)
        return _linux_sysmon(e)

    _MAC_LONG = re.compile(r"(\S+ \S+[+-]\d{4})\s+(0x[0-9a-f]+)\s+([A-Z]\w+)\s+(0x[0-9a-f]+)\s+(\d+)\s+\d+\s+(.+?): (.*)$", re.S)
    _MAC_SYSLOG = re.compile(r"(\S+ \S+[+-]\d{4})  (\S+) (.+?)\[(\d+)\]: (.*)$", re.S)
    _MAC_SHORT = re.compile(r"(\S+ \S+) +(Df|Db|I|E|F|A|N|St|L)\s+(.+?)\[(\d+):[0-9a-f]+\] ?(.*)$", re.S)
    _MAC_LEVELS = {"default": "notice", "df": "notice", "info": "info", "i": "info", "debug": "debug", "db": "debug", "error": "error", "e": "error", "fault": "crit", "f": "crit"}

    def mac(self, line: str) -> Event | None:
        if line[:1] != "2":
            return None
        if m := self._MAC_LONG.match(line):
            when, _thread, kind, _activity, pid, name, text = m.groups()
            host = ""
        elif m := self._MAC_SYSLOG.match(line):
            when, host, name, pid, text = m.groups()
            kind = ""
        elif m := self._MAC_SHORT.match(line):
            when, kind, name, pid, text = m.groups()
            host = ""
        else:
            return None
        t = parse_time(when)
        if t is None:
            return None
        e = Event(self.at(t), self._MAC_LEVELS.get(kind.lower(), ""), host="" if host == "localhost" else host, program=name, pid=int(pid), log="macOS log")
        if x := re.match(r"\(([^)]*)\) ", text):
            e.more["part"] = x[1]
            text = text[x.end():]
        if x := re.match(r"\[([\w.-]+):([^\]]*)\] ", text):
            e.more.update(subsystem=x[1], category=x[2])
            text = text[x.end():]
        e.message = text
        self.on_a_mac(e)
        return e

    @staticmethod
    def on_a_mac(e: Event) -> None:
        """Since macOS 15, sudo leaves no word of who ran what. These are what's left of it."""
        _words(e)
        if e.program == "sudo" and e.message == "Reading config":
            e.what = "admin-tried"
        elif e.program == "opendirectoryd" and (m := re.match(r"Authentication (succeeded|failed) for ", e.message)):
            e.what = "password-accepted" if m[1] == "succeeded" else "password-refused"

    # ---- web servers
    def combined(self, line: str) -> Event | None:
        got = FORMATS["combined"].parse(line)
        if got is None or not isinstance(got["time"], _dt.datetime):
            return None
        who = _address(got["ip"])
        e = Event(self.at(got["time"]), user=str(got["user"] or ""), address=who, log="web server",
                  message=" ".join(str(got[k]) for k in ("method", "path", "status") if got[k] is not None),
                  more={k: v for k, v in got.items() if v is not None and k not in ("time", "ip", "user")})
        if not who:
            e.more["from"] = got["ip"]
        _request(e, got["status"])
        return e

    _NGINX = re.compile(r"(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \[(\w+)\] (\d+)#\d+: (?:\*\d+ )?(.*)$", re.S)

    def nginx(self, line: str) -> Event | None:
        m = self._NGINX.match(line)
        if not m:
            return None
        e = Event(self.at(_iso(m[1])), _level(m[2]), program="nginx", pid=int(m[3]), message=m[4], log="nginx errors")
        if x := re.search(r", client: ([^,\s]+)", m[4]):
            e.address = _address(x[1])
        if x := re.search(r', request: "([^"]*)"', m[4]):
            e.more["request"] = x[1]
        return e

    _APACHE = re.compile(r"\[(\w{3}) (\w{3}) +(\d+) (\d\d:\d\d:\d\d)(?:\.\d+)? (\d{4})\] \[(?:([\w-]*):)?(\w+)\] (?:\[pid (\d+)[^\]]*\] )?(?:\[client ([^\]]+)\] )?(.*)$", re.S)

    def apache(self, line: str) -> Event | None:
        m = self._APACHE.match(line) if line[:1] == "[" else None
        if not m or m[2] not in _MONTHS:
            return None
        t = parse_time(f"{m[5]}-{_MONTHS[m[2]]:02}-{int(m[3]):02}T{m[4]}")
        if t is None:
            return None
        e = Event(self.at(t), _level(m[7]), program="apache", pid=_whole(m[8] or 0), message=m[10], log="Apache errors", more={"part": m[6]} if m[6] else {})
        if m[9]:
            e.address = _address(m[9])
            if not e.address:
                address, _, port = m[9].rpartition(":")
                e.address, e.port = _address(address), _whole(port)
        return e

    # ---- firewalls, and IIS, which writes its log the same way as Windows Firewall
    def w3c(self, line: str) -> Event | None:
        if line[:1] == "#":
            if line[:8].lower() == "#fields:":
                self.columns = line[8:].split()
                self.windows = _reader() if "src-ip" in line.lower() else None
                if self.windows:
                    self.windows(line)
            return None
        if self.windows is not None:
            x = self.windows(line)
            if x is None:
                return None
            e = Event(self.at(parse_time(x.when)), message=x.text, log="Windows Firewall")
            _firewall(e, x)
            return e
        cells = line.split()
        if not self.columns or len(cells) != len(self.columns):
            return None
        got = {k: v for k, v in zip(self.columns, cells) if v != "-"}
        t = parse_time(f"{got.get('date', '')}T{got.get('time', '')}")
        if t is None:
            return None
        path = got.get("cs-uri-stem", "") + (f"?{got['cs-uri-query']}" if "cs-uri-query" in got else "")
        e = Event(_here(t, _dt.timezone.utc), host=got.get("s-computername", ""), user=got.get("cs-username", ""), address=_address(got.get("c-ip")), log="IIS",
                  message=" ".join(x for x in (got.get("cs-method", ""), path, got.get("sc-status", "")) if x), more={k: v for k, v in got.items() if k not in ("date", "time")})
        if "sc-status" in got:
            _request(e, got["sc-status"])
        return e

    def pf(self, line: str) -> Event | None:
        x = _reader()(line) if "rule " in line and " > " in line and " OUT=" not in line else None
        if x is None:
            return None
        e = Event(self.at(parse_time(x.when)), message=x.text, log="pf")
        _firewall(e, x)
        return e

    # ---- programs' own
    _APP = re.compile(rf"\[?({_ISO})\]?(?=[\s\]|:-])[\s|:]*(.*)$", re.S)
    _WORDS = "TRACE|DEBUG|INFO|INFORMATION|NOTICE|LOG|WARN|WARNING|ERROR|ERR|SEVERE|CRIT|CRITICAL|ALERT|FATAL|PANIC|EMERG"
    _APP_LEVEL = re.compile(rf"(?:\[[\w#.:/ -]*\] )?[\[<(]?({_WORDS}|{_WORDS.lower()})[\])>]?(?=[\s:|-]|$)[\s:|-]*")
    _APP_DASHES = re.compile(rf"- ([\w.\-/]+) - ({_WORDS}) - ")

    def program(self, line: str) -> Event | None:
        m = self._APP.match(line)
        t = _iso(m[1]) if m else None
        if m is None or t is None:
            return None
        e, text = Event(self.at(t), log="program's log"), m[2]
        if x := self._APP_DASHES.match(text):
            e.program, e.level = x[1], _level(x[2])
            text = text[x.end():]
        elif x := self._APP_LEVEL.match(text):
            e.level = _level(x[1])
            text = text[x.end():]
            if y := re.match(r"\[?([A-Za-z_][\w.\-/]*)\]?: ", text):
                e.program = y[1]
                text = text[y.end():]
        e.message = text
        return e

    def audit(self, line: str) -> Event | None:
        """A line of Linux's audit log. It's only a part of an event: :meth:`joined` makes one of them."""
        if "type=" not in line[:300]:
            return None
        x = read_record(line)
        return None if x is None else Event(log="audit log", more={"_": x})

    def joined(self, x: AuditEvent) -> Event:
        """The parts of one event of the audit log as one."""
        got = _summed(x, self.programs)
        return Event(_moment(x.records[0].when), log="audit log", raw="\n".join(x.raw), **got)

    def logfmt(self, line: str) -> Event | None:
        got = FORMATS["logfmt"].parse(line)
        return None if got is None else self.fields(got, "key=value")

    # ---- JSON
    def json(self, line: str) -> Event | None:
        if not line.lstrip()[:1] == "{":
            return None
        try:
            got = json.loads(line)
        except (ValueError, RecursionError):
            return None
        return self.thing(got) if isinstance(got, dict) else None

    def thing(self, got: dict[str, Any]) -> Event | None:
        """One JSON object."""
        if "__REALTIME_TIMESTAMP" in got:
            return self.journal(got)
        if "eventMessage" in got and "processImagePath" in got:
            return self.mac_json(got)
        return self.fields(_flat(got), "JSON")

    def journal(self, got: dict[str, Any]) -> Event:
        def said(*names: str) -> str:
            for n in names:
                v = got.get(n)
                if isinstance(v, list):                                # words that aren't plain text come as numbers, and a field can be there twice
                    v = bytes(x & 255 for x in v).decode("utf-8", "replace") if v and all(isinstance(x, int) for x in v) else v[0] if v else ""
                if v:
                    return str(v)
            return ""
        t = _whole(said("__REALTIME_TIMESTAMP"))
        pri = said("PRIORITY")
        e = Event(_moment(t / 1e6), _LEVEL[7 - int(pri)] if pri in tuple("01234567") else "", host=said("_HOSTNAME"), program=said("SYSLOG_IDENTIFIER", "_COMM"),
                  message=said("MESSAGE"), pid=_whole(said("_PID", "SYSLOG_PID")), log="systemd journal")
        for name, key in (("unit", "_SYSTEMD_UNIT"), ("uid", "_UID"), ("file", "_EXE"), ("command", "_CMDLINE"), ("service", "UNIT")):
            if v := said(key):
                e.more[name] = v
        _words(e)
        return _linux_sysmon(e)

    def mac_json(self, got: dict[str, Any]) -> Event:
        e = Event(self.at(parse_time(got.get("timestamp"))), self._MAC_LEVELS.get(str(got.get("messageType") or "").lower(), ""),
                  program=str(got["processImagePath"] or "").rpartition("/")[2], message=str(got["eventMessage"] or ""), pid=_whole(got.get("processID") or 0), log="macOS log")
        for name, key in (("subsystem", "subsystem"), ("category", "category"), ("file", "processImagePath"), ("part", "senderImagePath"), ("uid", "userID")):
            if v := got.get(key):
                e.more[name] = v
        self.on_a_mac(e)
        return e

    _NAMES = (("message", ("message", "msg", "text", "event", "log")), ("host", ("host", "hostname", "host.name", "computer")),
              ("program", ("program", "app", "service", "service.name", "application", "logger", "component", "process.name", "process", "name")),
              ("user", ("user", "username", "user.name", "user_name", "userid", "user_id")),
              ("address", ("ip", "client_ip", "clientip", "remote_ip", "remote_addr", "source_ip", "src_ip", "source.ip", "client.ip", "client.address", "request.remote_ip",
                           "address", "remote", "client")), ("port", ("port", "source.port", "client_port", "src_port")), ("pid", ("pid", "process.pid", "process_id")))

    def fields(self, got: dict[str, Any], log: str) -> Event | None:
        """Fields with names of a program's own choosing: the usual ones find their place, and the rest go in ``more``."""
        if not got:
            return None
        names = {k.lower(): k for k in reversed(got)}
        e = Event(log=log)
        used = set()
        for name in ("time", "timestamp", "@timestamp", "ts", "datetime", "date", "t", "eventtime", "event_time", "start_time"):
            if name in names and (t := _any_time(got[names[name]])) is not None:
                e.when = self.at(t)
                used.add(names[name])
                break
        for name in ("level", "severity", "loglevel", "log.level", "levelname", "lvl", "priority"):
            if name in names and (level := _level(got[names[name]])):
                e.level = level
                used.add(names[name])
                break
        for place, options in self._NAMES:
            for name in options:
                v = got.get(names.get(name, ""))
                if v is None or v == "" or names[name] in used:
                    continue
                v = _address(v) if place == "address" else _whole(v) if place in ("port", "pid") else str(v)
                if v:
                    setattr(e, place, v)
                    used.add(names[name])
                    break
        e.more = {k: v for k, v in got.items() if k not in used and v is not None}
        low = {k: got[names[k]] for k in ("status", "status_code", "method", "path", "uri", "url", "request.method", "request.uri", "http.response.status_code") if k in names}
        status = next((low[k] for k in ("status", "status_code", "http.response.status_code") if k in low), None)
        way = next((low[k] for k in ("path", "uri", "url", "request.uri") if k in low), None)
        if way is not None and 100 <= _whole(status) <= 599:
            _request(e, status)
            if not e.message:
                e.message = " ".join(str(x) for x in (low.get("method") or low.get("request.method"), way, status) if x)
        if not e.message:
            e.message = " ".join(f"{k}={v}" for k, v in list(e.more.items())[:12])
        return e


def _moment(seconds: float) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromtimestamp(seconds, _dt.timezone.utc).astimezone()
    except (OSError, OverflowError, ValueError):
        return None


def _any_time(v: Any) -> _dt.datetime | None:
    if isinstance(v, str) and re.fullmatch(r"\d{10}(\.\d+)?|\d{13}", v):
        v = float(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 1e15 <= v < 1e19:         # millionths or billionths of a second
        v = v / 1e6 if v < 1e17 else v / 1e9
    return _iso(v) if isinstance(v, str) and re.match(r"\d{4}[-/]\d\d[-/]\d\d[T ]\d\d:", v) else parse_time(v)


def _level(v: Any) -> str:
    """A log's word or number for how serious it is, as one of ours."""
    if v is None or isinstance(v, bool):
        return ""
    t = str(v).strip().lower()
    if t in LEVELS:
        return _LEVEL[LEVELS[t]]
    if t in ("log", "severe"):
        return "info" if t == "log" else "error"
    if t.isdigit() and len(t) < 3:                                     # syslog counts down to 0, some programs up to 60
        n = int(t)
        return _LEVEL[7 - n] if n < 8 else {10: "debug", 20: "debug", 30: "info", 40: "warn", 50: "error", 60: "crit"}.get(n, "")
    return ""


def _flat(got: dict[str, Any], before: str = "", depth: int = 0) -> dict[str, Any]:
    """Objects in objects as ``a.b``. Lists stay as JSON."""
    out: dict[str, Any] = {}
    for k, v in got.items():
        name = before + str(k)
        if isinstance(v, dict) and v and depth < 4:
            out.update(_flat(v, name + ".", depth + 1))
        else:
            out[name] = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
    return out


# -------------------------------------------------------------- Windows events
_SECURITY, _SERVICES = "Microsoft-Windows-Security-Auditing", "Service Control Manager"
_DEFENDER, _UPDATES, _SYSMON = "Microsoft-Windows-Windows Defender", "Microsoft-Windows-WindowsUpdateClient", "Microsoft-Windows-Sysmon"
_IDS: dict[tuple[str, int], tuple[str, str]] = {
    (_SECURITY, 4624): ("sign-in", "{TargetUserName} signed in"), (_SECURITY, 4625): ("sign-in-failed", "{TargetUserName} couldn't sign in"),
    (_SECURITY, 4634): ("sign-out", "{TargetUserName} signed out"), (_SECURITY, 4647): ("sign-out", "{TargetUserName} signed out"),
    (_SECURITY, 4672): ("admin", "{SubjectUserName} signed in with administrator rights"),
    (_SECURITY, 4688): ("program-started", "{NewProcessName} was started by {SubjectUserName}: {CommandLine}"), (_SECURITY, 4697): ("service-added", "the service {ServiceName} was installed: {ServiceFileName}"),
    (_SECURITY, 4698): ("task-added", "the scheduled task {TaskName} was made"), (_SECURITY, 4720): ("account-added", "the account {TargetUserName} was made by {SubjectUserName}"),
    (_SECURITY, 4722): ("account-changed", "the account {TargetUserName} was turned on by {SubjectUserName}"),
    (_SECURITY, 4725): ("account-changed", "the account {TargetUserName} was turned off by {SubjectUserName}"),
    (_SECURITY, 4726): ("account-removed", "the account {TargetUserName} was removed by {SubjectUserName}"),
    (_SECURITY, 4738): ("account-changed", "the account {TargetUserName} was changed by {SubjectUserName}"),
    (_SECURITY, 4723): ("password-changed", "{SubjectUserName} went to change the password of {TargetUserName}"),
    (_SECURITY, 4724): ("password-changed", "{SubjectUserName} went to reset the password of {TargetUserName}"),
    (_SECURITY, 4728): ("account-changed", "{SubjectUserName} added {MemberName} {MemberSid} to the group {TargetUserName}"),
    (_SECURITY, 4732): ("account-changed", "{SubjectUserName} added {MemberName} {MemberSid} to the group {TargetUserName}"),
    (_SECURITY, 4756): ("account-changed", "{SubjectUserName} added {MemberName} {MemberSid} to the group {TargetUserName}"),
    (_SECURITY, 4740): ("account-locked", "the account {TargetUserName} was locked"), (_SECURITY, 4616): ("time-changed", "the clock was changed by {SubjectUserName}"),
    (_SECURITY, 5152): ("blocked", "the firewall stopped a packet"), (_SECURITY, 5157): ("blocked", "the firewall stopped a connection of {Application}"),
    (_SECURITY, 5156): ("allowed", "the firewall let a connection of {Application} through"),
    ("Microsoft-Windows-Eventlog", 1102): ("log-cleared", "the Security log was cleared by {SubjectUserName}"),
    ("Microsoft-Windows-Eventlog", 104): ("log-cleared", "the {Channel} log was cleared by {SubjectUserName}"),
    (_SERVICES, 7045): ("service-added", "the service {ServiceName} was installed: {ImagePath}"), (_SERVICES, 7034): ("service-failed", "the service {param1} stopped unexpectedly"),
    (_SERVICES, 7031): ("service-failed", "the service {param1} stopped unexpectedly"), (_SERVICES, 7000): ("service-failed", "the service {param1} couldn't start"),
    (_SERVICES, 7036): ("", "the service {param1}: {param2}"),
    ("EventLog", 6005): ("computer-started", "the computer started"), ("EventLog", 6006): ("computer-stopped", "the computer was shut down"),
    ("EventLog", 6008): ("", "the last shutdown wasn't expected"), ("Microsoft-Windows-Kernel-Power", 41): ("", "the computer started again without having been shut down properly"),
    ("User32", 1074): ("", "{param7} asked for the computer to {param5}"),
    (_DEFENDER, 1116): ("malware-found", "Defender found {Threat Name} in {Path}"), (_DEFENDER, 1117): ("malware-found", "Defender acted on {Threat Name}: {Action Name}"),
    ("Application Error", 1000): ("program-crashed", "{first} crashed"),
    # Windows' own sentences aren't in an .evtx file, so the commonest have one here
    (_SECURITY, 4648): ("", "{SubjectUserName} used the password of {TargetUserName} for {TargetServerName}"), (_SECURITY, 4689): ("", "{ProcessName} ended"),
    (_SECURITY, 4699): ("", "{SubjectUserName} removed the scheduled task {TaskName}"), (_SECURITY, 4702): ("", "{SubjectUserName} changed the scheduled task {TaskName}"),
    (_SECURITY, 4729): ("account-changed", "{SubjectUserName} took {MemberName} {MemberSid} out of the group {TargetUserName}"),
    (_SECURITY, 4733): ("account-changed", "{SubjectUserName} took {MemberName} {MemberSid} out of the group {TargetUserName}"),
    (_SECURITY, 4757): ("account-changed", "{SubjectUserName} took {MemberName} {MemberSid} out of the group {TargetUserName}"),
    (_SECURITY, 4767): ("account-changed", "the account {TargetUserName} was unlocked by {SubjectUserName}"),
    (_SECURITY, 4771): ("sign-in-failed", "{TargetUserName} couldn't sign in to the domain"),
    (_SECURITY, 4781): ("account-changed", "the account {OldTargetUserName} was renamed {NewTargetUserName} by {SubjectUserName}"),
    (_SECURITY, 5140): ("", "{SubjectUserName} opened the shared folder {ShareName}"),
    (_SERVICES, 7023): ("service-failed", "the service {param1} stopped with an error: {param2}"),
    (_SERVICES, 7040): ("", "the service {param1} went from starting {param2} to {param3}"),
    ("Microsoft-Windows-Kernel-General", 1): ("", "the clock went from {OldTime} to {NewTime}"), ("Microsoft-Windows-Kernel-General", 12): ("", "Windows started"),
    ("Microsoft-Windows-Kernel-General", 13): ("", "Windows is shutting down"), ("Microsoft-Windows-Kernel-Power", 42): ("", "the computer went to sleep"),
    ("Microsoft-Windows-Kernel-Power", 107): ("", "the computer woke up"), (_UPDATES, 19): ("", "installed the update {updateTitle}"),
    (_UPDATES, 20): ("", "couldn't install the update {updateTitle}: {errorCode}"), (_UPDATES, 43): ("", "started to install the update {updateTitle}"),
    (_UPDATES, 44): ("", "started to download the update {updateTitle}"), ("MsiInstaller", 1033): ("", "installed {data1} {data2}"),
    ("MsiInstaller", 1034): ("", "removed {data1} {data2}"),
    **{(x, n): y for x in ("Microsoft-Windows-PowerShell", "PowerShellCore") for n, y in (
        (4103, ("", "PowerShell ran: {Payload}")), (4104, ("", "PowerShell was given: {ScriptBlockText}")))},
    ("PowerShell", 400): ("", "PowerShell started: {HostApplication}"), ("PowerShell", 403): ("", "PowerShell stopped: {HostApplication}"),
    ("PowerShell", 600): ("", "PowerShell got its {data1} ready: {HostApplication}"),
    (_SYSMON, 1): ("program-started", "{Image} was started by {User}: {CommandLine}"), (_SYSMON, 3): ("", "{Image} connected {SourceIp} to {DestinationIp} port {DestinationPort}"),
    (_SYSMON, 5): ("", "{Image} ended"), (_SYSMON, 11): ("", "{Image} made the file {TargetFilename}"), (_SYSMON, 22): ("", "{Image} looked up {QueryName}"),
    (_SYSMON, 2): ("", "{Image} changed the time of {TargetFilename}"), (_SYSMON, 4): ("", "Sysmon: {State}"), (_SYSMON, 6): ("", "the driver {ImageLoaded} was loaded"),
    (_SYSMON, 7): ("", "{Image} loaded {ImageLoaded}"), (_SYSMON, 8): ("", "{SourceImage} started a thread in {TargetImage}"), (_SYSMON, 9): ("", "{Image} read {Device} directly"),
    (_SYSMON, 10): ("", "{SourceImage} opened {TargetImage}"), (_SYSMON, 12): ("", "{Image}: {EventType} {TargetObject}"), (_SYSMON, 13): ("", "{Image} set {TargetObject} to {Details}"),
    (_SYSMON, 14): ("", "{Image} renamed {TargetObject} to {NewName}"), (_SYSMON, 15): ("", "{Image} made the hidden part {TargetFilename}"),
    (_SYSMON, 16): ("", "Sysmon was given the settings {Configuration}"), (_SYSMON, 17): ("", "{Image} made the pipe {PipeName}"), (_SYSMON, 18): ("", "{Image} opened the pipe {PipeName}"),
    (_SYSMON, 19): ("", "{User} added the WMI filter {Name}: {Query}"), (_SYSMON, 20): ("", "{User} added {Name} for WMI to run: {Destination}"),
    (_SYSMON, 21): ("", "{User} tied {Consumer} to {Filter}"), (_SYSMON, 23): ("", "{Image} deleted {TargetFilename}"), (_SYSMON, 24): ("", "{Image} changed the clipboard"),
    (_SYSMON, 25): ("", "{Image} was changed as it ran: {Type}"), (_SYSMON, 26): ("", "{Image} deleted {TargetFilename}"), (_SYSMON, 27): ("blocked", "{Image} was kept from saving {TargetFilename}"),
    (_SYSMON, 28): ("blocked", "{Image} was kept from wiping {TargetFilename}"), (_SYSMON, 29): ("", "{Image} saved the program {TargetFilename}"), (_SYSMON, 255): ("", "Sysmon went wrong: {Description}"),
}
_SIGN_IN_KINDS = {"2": "at the computer", "3": "over the network", "4": "a scheduled task", "5": "a service", "7": "unlocked the screen", "8": "over the network, with a readable password",
                  "9": "with other credentials", "10": "remote desktop", "11": "at the computer, with a remembered password"}
_WHY_NOT = {"0xc0000064": "there's no such account", "0xc000006a": "the wrong password", "0xc0000234": "the account is locked", "0xc0000072": "the account is turned off",
            "0xc000006f": "not at this time of day", "0xc0000070": "not from this computer", "0xc0000193": "the account has expired", "0xc0000071": "the password has expired",
            "0xc0000224": "the password must be changed first", "0xc000015b": "not allowed to sign in this way"}
_BAD_XML = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _windows_event(text: str) -> Event | None:
    """One ``<Event>`` of Windows' XML."""
    try:
        root = _xml.fromstring(_BAD_XML.sub("\ufffd", text))
    except (_xml.ParseError, ValueError):
        return None

    def find(parent: Any, name: str) -> Any:
        return next((x for x in parent if x.tag.rpartition("}")[2] == name), None) if parent is not None else None

    def words(parent: Any, name: str) -> str:
        x = find(parent, name)
        return (x.text or "").strip() if x is not None else ""
    system = find(root, "System")
    if system is None:
        return None
    provider, stamp, process = (find(system, x) for x in ("Provider", "TimeCreated", "Execution"))
    source = (provider.get("Name") or provider.get("EventSourceName") or "") if provider is not None else ""
    source = _SYSMON if source == "Linux-Sysmon" else source
    number = _whole(words(system, "EventID"))
    data: dict[str, str] = {}
    part = find(root, "EventData")
    for n, x in enumerate(part if part is not None else (), 1):
        data[x.get("Name") or f"data{n}"] = (x.text or "").strip()
    more_data = find(root, "UserData")
    for x in more_data.iter() if more_data is not None else ():
        if not len(x) and x.text and x.text.strip():
            data[x.tag.rpartition("}")[2]] = x.text.strip()
    data = {k: v for k, v in data.items() if v not in ("", "-")}
    if source == "PowerShell" and "HostApplication" not in data and (m := re.search(r"^\s*HostApplication=(.*)$", "\n".join(data.values()), re.M)) and m[1].strip():
        data["HostApplication"] = m[1].strip()                         # one of many things in one long text
    if source == "Application Error" and "AppName" not in data and "data1" in data:
        data["AppName"] = data["data1"]
    levels = {"1": "crit", "2": "error", "3": "warn", "4": "info", "5": "debug", "0": "info"}
    t = parse_time(stamp.get("SystemTime")) if stamp is not None else None
    e = Event(_here(t, _dt.timezone.utc) if t else None, levels.get(words(system, "Level"), ""), host=words(system, "Computer"), program=source.removeprefix("Microsoft-Windows-"),
              pid=_whole(process.get("ProcessID") or 0) if process is not None else 0, log=f"Windows {words(system, 'Channel') or 'events'}",
              more={"event": number, "record": _whole(words(system, "EventRecordID") or 0), **data})
    meaning, plain = _IDS.get((source, number), ("", ""))
    if source == _SECURITY and int(_whole(words(system, "Keywords") or 0)) & (1 << 52) and e.level == "info":        # a refusal, which Windows gives the level of any other
        e.level = "warn"
    e.what = meaning
    subject = data.get("SubjectUserName", "")
    if number in (4728, 4732, 4756) and source == _SECURITY:
        e.user = data.get("MemberName", "") or data.get("MemberSid", "")
    else:
        e.user = data.get("TargetUserName", "") or data.get("NewTargetUserName", "") or subject or (data.get("User", "") if source == _SYSMON else "")
    if number == 7036 and source == _SERVICES:
        e.what = {"running": "service-started", "stopped": "service-stopped"}.get(data.get("param2", "").lower(), "")
    if number in (4624, 4672) and source == _SECURITY and re.match(r"S-1-5-(18|19|20|90-|96-)", data.get("TargetUserSid", "") if number == 4624 else data.get("SubjectUserSid", "")):
        e.what = ""                                                    # Windows itself, many times an hour: not somebody
    e.address = _address(data.get("IpAddress") or data.get("SourceAddress") or data.get("ClientAddress"))
    e.port = _whole(data.get("IpPort") or data.get("SourcePort") or 0)
    if number in (5152, 5156, 5157) and source == _SECURITY and data.get("Direction") == "%%14593":                  # going out
        e.address, e.port = _address(data.get("DestAddress")), _whole(data.get("DestPort") or 0)
    if number == 3 and source == _SYSMON:
        there = "Destination" if data.get("Initiated") == "true" else "Source"
        e.address, e.port = _address(data.get(there + "Ip")), _whole(data.get(there + "Port") or 0)
    shown = words(find(root, "RenderingInfo"), "Message")
    if plain:
        first = data.get("AppName", "") or data.get("data1", "")

        def value(m: re.Match[str]) -> str:
            v = first if m[1] == "first" else words(system, "Channel") if m[1] == "Channel" and "Channel" not in data else data.get(m[1], "")
            # a number that Windows has words for, and the file doesn't
            return v if not re.fullmatch(r"%%\d+", v) else f"error {v[2:]}" if source == _SERVICES else ""
        e.message = re.sub(r"  +", " ", re.sub(r"\{([\w ]+)\}", value, plain)).strip().removesuffix(":")
        kind, why = _SIGN_IN_KINDS.get(data.get("LogonType", "")), _WHY_NOT.get(data.get("SubStatus", "").lower()) or _WHY_NOT.get(data.get("Status", "").lower())
        if number in (4624, 4625) and kind:
            e.message += f" ({kind})"
        if number == 4625 and why:
            e.message += f": {why}"
        if shown:
            e.more["said"] = shown
    else:
        e.message = shown or f"event {number}" + (": " + ", ".join(f"{k}={v}" for k, v in list(data.items())[:8]) if data else "")
    return e


def _linux_sysmon(e: Event) -> Event:
    """Sysmon for Linux writes Windows' XML in the system log."""
    if e.program.lower() != "sysmon" or not e.message.startswith("<Event>"):
        return e
    got = _windows_event(e.message)
    if got is None:
        return e
    got.log, got.when, got.host = "Sysmon for Linux", got.when or e.when, got.host or e.host
    return got


# ---------------------------------------------------------------- whole files
_JOIN = 500                                                            # lines that can belong to one event
_LONG = 1 << 20                                                        # letters of a line read at once
_SAMPLE = 200
_PCAP = (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d", b"\x0a\x0d\x0d\x0a")
_HEADINGS = re.compile(r"Timestamp +(?:Thread|\(process\)|Ty +Process)|Filtering the log data using|Skipping (?:info|debug)|-- (?:Logs begin|Journal begins|No entries|Boot |Reboot)")


class _Again(io.RawIOBase):
    """What's been read from a file, and then the rest of it."""

    def __init__(self, head: bytes, rest: Any) -> None:
        self.head, self.rest = head, rest

    def readable(self) -> bool:
        return True

    def readinto(self, room: Any) -> int:
        if self.head:
            got, self.head = self.head[:len(room)], self.head[len(room):]
        else:
            got = self.rest.read1(len(room)) if hasattr(self.rest, "read1") else self.rest.read(len(room))
        room[:len(got)] = got
        return len(got)


class LogFile:
    """One log, read as it's gone through: ``for event in LogFile(path)``. Afterwards ``format`` says what it was, ``count`` how many events it
    had and ``unread`` how many of its lines fitted nothing (they're events with only a message). ``damaged`` counts the places in an .evtx file
    that can't be read. It can be gone through once.

    :param source: a file, what's open already (in bytes), or lines of text. Files packed with gzip, bzip2 or xz are unpacked. Lines that are
        still coming can have a None among them when there's nothing more for now, so that the last event isn't held back
    :param name: what to call it
    :param zone: the time zone of times that don't say theirs (this computer's unless you say)
    :param newest: the day it was last written to, for times without a year
    :param like: earlier lines of the same log, to tell what kind it is by
    :param formats: formats of your own to try first on every line. Without any, the ones that are kept (:func:`~hearthglyph.bench.logformat.keep_format`)
        are used for the logs they're for
    :raises LogError: it can't be read, or isn't a log in text
    """

    optional = False                                                   # whether the rest can be read without it

    def __init__(self, source: "str | os.PathLike[str] | BinaryIO | Iterable[str | None]", name: str = "", zone: _dt.tzinfo | None = None, newest: _dt.date | None = None,
                 like: Iterable[str] = (), formats: "Sequence[LogFormat] | None" = None):
        self.like = list(like)
        self.formats = formats
        self.name = name or (os.fspath(source) if isinstance(source, (str, os.PathLike)) else "the input")
        self.zone, self.newest = zone, newest
        self.source = source
        self.format = ""
        self.count = self.unread = self.damaged = 0

    @property
    def trouble(self) -> str:
        """What to say about the places that are ``damaged``."""
        return f"{self.name}: it's damaged in {self.damaged:,} place{'s' if self.damaged > 1 else ''}, or was copied while in use; the rest is read" if self.damaged else ""

    def __iter__(self) -> Iterator[Event]:
        for e in self._events():
            self.count += 1
            yield e

    def _events(self) -> Iterator[Event]:
        if isinstance(self.source, (str, os.PathLike)):
            try:
                f = open(self.source, "rb")
                self.newest = self.newest or _dt.date.fromtimestamp(os.fstat(f.fileno()).st_mtime)
            except (OSError, ValueError, OverflowError) as e:
                raise LogError(f"can't read {self.name}: {getattr(e, 'strerror', '') or e}", hint="it may need sudo" if isinstance(e, PermissionError) else None) from None
            with f:
                yield from self._bytes(f)
        elif hasattr(self.source, "read"):
            yield from self._bytes(self.source)                        # type: ignore[arg-type]
        else:
            yield from self._lines(iter(self.source))                  # type: ignore[arg-type]

    def _bytes(self, f: Any) -> Iterator[Event]:
        try:
            for _ in range(3):                                         # packed, even twice
                f = f if hasattr(f, "peek") else io.BufferedReader(f)
                head = f.peek(4096)[:4096]
                if len(head) < 4096:                                   # a program may print its first letters by themselves, and what it is can't be told from those
                    head = b""
                    while len(head) < 4096 and (got := f.read(4096 - len(head))):
                        head += got
                    f = io.BufferedReader(_Again(head, f))
                opener = gzip.open if head[:2] == b"\x1f\x8b" else bz2.open if head[:3] == b"BZh" else lzma.open if head[:6] == b"\xfd7zXZ\0" else None
                if opener is None:
                    break
                f = opener(f, "rb")
            if head[:8] == EVTX_START:
                yield from self._saved(f)
                return
            if head[:8] == b"LPKSHHRH":
                raise LogError(f"{self.name} is the journal's own file", hint=f"journalctl --file {self.name} -o json > journal.json makes one that can be read")
            if head[:4] in _PCAP:
                yield from self._capture(f.read())
                return
            wide = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-16-le" if head[:2] == b"<\0" else ""       # Windows' XML may not say
            if not wide and b"\0" in head:
                raise LogError(f"{self.name} isn't a log in text")
            text = io.TextIOWrapper(f, encoding=wide or "utf-8-sig", errors="replace")
            start = head.decode(wide or "utf-8", "replace").lstrip("\ufeff \t\r\n")
            if start.startswith("<") and re.search(r"<Events?[\s>]", start):
                yield from self._xml(text)
            elif re.match(r"\[\s*(?:\{|\]\s*$)", start):
                yield from self._list(text)
            else:
                yield from self._lines(iter(lambda: text.readline(_LONG), ""))
        except (EOFError, zlib.error, lzma.LZMAError, gzip.BadGzipFile) as e:
            raise LogError(f"{self.name} is damaged, or not all of it is there: {e}") from None
        except OSError as e:
            raise LogError(f"can't read {self.name}: {e.strerror or e}") from None

    def _capture(self, data: bytes) -> Iterator[Event]:
        self.format = "pf"
        try:
            entries = _parse_firewall(data)
        except FirewallError as e:
            raise LogError(f"{self.name}: {e.message}", hint=e.hint) from None
        for x in entries:
            t = parse_time(x.when)
            e = Event(_here(t, None) if t else None, message=x.text, log="pf", raw=x.text)
            _firewall(e, x)
            yield e

    def _saved(self, f: Any) -> Iterator[Event]:
        self.format = "Windows events"
        try:
            for x in read_evtx(f):
                e = _windows_event(x.xml) if x.xml else None
                if e is None:                                          # what's known of it is still worth having
                    self.damaged += 1
                    said = f"event {x.number} is damaged, and can't be read" if x.number else "part of the file is damaged: an event or more is lost here"
                    e = Event(_here(x.written, None) if x.written else None, message=said, log="Windows events", more={"record": x.number} if x.number else {})
                e.raw = x.xml or e.message
                yield e
        except EvtxError as e:
            raise LogError(f"{self.name}: {e.message}") from None

    def _xml(self, text: Any) -> Iterator[Event]:
        self.format = "Windows events"
        rest = ""
        while True:
            got = text.read(1 << 18)
            rest += got
            while (end := rest.find("</Event>")) >= 0:
                one, rest = rest[:end + 8], rest[end + 8:]
                begin = re.search(r"<Event[\s>]", one)
                if begin:
                    raw = one[begin.start():]
                    e = _windows_event(raw)
                    if e is None:
                        self.unread += 1
                        e = Event(message=raw, log="Windows events")
                    e.raw = raw
                    yield e
            if not got:
                break
        begin = re.search(r"<Event[\s>]", rest)
        if begin:                                                      # it was cut off part way through one
            self.unread += 1
            yield Event(message=rest[begin.start():].strip(), log="Windows events", raw=rest[begin.start():].strip())

    def _list(self, text: Any) -> Iterator[Event]:
        self.format = "JSON"
        whole = text.read(256 * _LONG + 1)
        if len(whole) > 256 * _LONG:
            raise LogError(f"{self.name} is one JSON list, and too long to read whole", hint="save it with one object to a line")
        try:
            things = json.loads(whole)
        except (ValueError, RecursionError) as e:
            raise LogError(f"{self.name} starts as a JSON list, but can't be read: {e}") from None
        read = self._reader()
        for x in things:
            e = read.thing(x) if isinstance(x, dict) else None
            raw = json.dumps(x, ensure_ascii=False)
            if e is None:
                self.unread += 1
                e = Event(message=raw)
            e.raw = raw
            self.format = e.log or self.format
            yield e

    def _reader(self) -> _Lines:
        return _Lines(self.zone, self.newest)

    def _ours(self, sample: list[str]) -> "Sequence[LogFormat]":
        """The formats of your own that this log is read with."""
        if self.formats is not None:
            return self.formats
        from .logformat import _chosen, kept_formats
        kept = kept_formats()[0]
        return _chosen(kept, self.name, sample, self.zone, self.newest) if kept else ()

    def _lines(self, lines: Iterator["str | None"]) -> Iterator[Event]:
        """The events in lines of text. In Linux's audit log one is several of them, which can have others between."""
        open_ = _Joined()
        read = self._reader()
        for e in self._single(lines):
            if e is not None and e.log == "audit log" and "_" in e.more:
                for x in open_.add(e.more["_"], e.raw):
                    yield read.joined(x)
                continue
            for x in open_.rest():
                yield read.joined(x)
            if e is not None:
                yield e
        for x in open_.rest():
            yield read.joined(x)

    def _single(self, lines: Iterator["str | None"]) -> Iterator["Event | None"]:
        """An event to a line, or to a few that follow each other, and a None where there's nothing more for now."""
        sample: list[str] = list(self.like)
        first: list[str | None] = []
        for line in lines if not sample else ():
            first.append(line)
            if line is None or len(first) >= _SAMPLE:
                break
            sample.append(line)
        ours = self._ours(sample)

        def own(line: str) -> Event | None:
            return next((x for f in ours if (x := f.read(line, self.zone, self.newest)) is not None), None)
        trial = self._reader()
        fits = dict.fromkeys(trial.kinds, 0)
        for line in sample:
            for kind, read in trial.kinds.items():
                if line.strip() and not ours and read(line.rstrip("\r\n")) is not None:
                    fits[kind] += 1
                    break                                              # the first that fits: they're in order, surest first
        best = max(fits, key=lambda k: fits[k])
        if not fits[best] or best == "key=value" and fits[best] * 2 < sum(1 for x in sample if x.strip()):
            best = ""
        kinds = trial.kinds
        # key=value is found in any prose, so it's only tried on a log that is that
        order = ([kinds[best]] if best else []) + [read for kind, read in kinds.items() if kind not in (best, "key=value")]
        joins = any(f.joins for f in ours)
        timed = best in ("program's log", "nginx errors", "Apache errors")                # a line without a time goes on from the one before

        def every() -> Iterator["str | None"]:
            yield from first
            first.clear()
            yield from lines
        before: Event | None = None
        after: list[str] = []

        def finished(e: Event) -> Event:
            if after:
                e.message += "\n" + "\n".join(after)
                e.raw += "\n" + "\n".join(after)
                after.clear()
            return e
        for line in every():
            if line is None:                                           # nothing more for now
                if before is not None:
                    yield finished(before)
                    before = None
                yield None
                continue
            line = line.rstrip("\r\n").replace("\0", "")
            if not line.strip() or _HEADINGS.match(line) or line[:1] == "{" and re.match(r'\{"count":\d+,"finished":\d+\}$', line):
                continue
            mine = own(line) if ours else None
            goes_on = (best or ours) and before is not None and before.when is not None and len(after) < _JOIN
            if goes_on and mine is None and line[0] in " \t" and line.lstrip()[:1] != "{":
                after.append(line)
                continue
            if goes_on and mine is None and joins:
                after.append(line)
                continue
            e = mine or next((x for read in order if (x := read(line)) is not None), None)
            if e is None:
                if line[:1] == "#" and best == "Windows Firewall":     # its headings
                    continue
                if goes_on and timed:
                    after.append(line)
                    continue
                self.unread += 1
                e = Event(message=line)
            e.raw = line
            if before is not None:
                yield finished(before)
            before = e
            if e.log and (not self.format or not best):
                self.format = e.log
        if before is not None:
            yield finished(before)


# ---------------------------------------------------------------- several at once
@dataclass
class Reading:
    """What :func:`read_logs` found: the ``events`` in order of time, the ``files`` they're from, and the ``problems`` that kept something
    from being read. ``read`` counts every event there was, and ``left_out`` those that fitted but were too many to keep."""
    events: list[Event] = field(default_factory=list)
    files: list[LogFile] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    read: int = 0
    left_out: int = 0
    names: list[str] = field(default_factory=list)                     # every field there was, for a filter
    notes: list[str] = field(default_factory=list)                     # what's worth knowing about how it was read

    @property
    def unread(self) -> int:
        """How many lines fitted no kind of log. They're kept as they were written."""
        return sum(f.unread for f in self.files)

    @property
    def summary(self) -> str:
        """In a line."""
        def many(n: int, one: str) -> str:
            return f"{n:,} {one}{'s' * (n != 1)}"
        kinds = list(dict.fromkeys(f.format for f in self.files if f.format))
        out = f"{many(self.read, 'event')} from " + (os.path.basename(self.files[0].name) if len(self.files) == 1 else many(len(self.files), "file"))
        if kinds:
            out += f" ({', '.join(kinds[:4])}{', and others' if len(kinds) > 4 else ''})"
        shown = len(self.events) + self.left_out
        return out + (f", {shown:,} shown" if shown != self.read else "")


def _fits(where: str) -> Callable[[Event], bool]:
    if not where.strip():
        return lambda e: True
    tree = query_tree(where, orders={"level": LEVELS})
    keep = compile_query(where, orders={"level": LEVELS})
    named = _named(tree)

    def fits(e: Event) -> bool:
        row = e.row()
        for name in named:                                             # whatever its capitals, but one that's just the same comes first
            if name not in row:
                low = name.lower()
                row[name] = row[low] if low in row else next((v for k, v in row.items() if k.lower() == low), None)
        return keep(row)
    return fits


def _named(tree: tuple[Any, ...]) -> set[str]:
    """The fields a filter names."""
    if tree[0] in ("and", "or"):
        return {x for part in tree[1] for x in _named(part)}
    return _named(tree[1]) if tree[0] == "not" else {tree[1]} if tree[0] == "is" else set()


def _files_in(paths: Sequence["str | os.PathLike[str] | LogFile"], zone: _dt.tzinfo | None, problems: list[str],
              formats: "Sequence[LogFormat] | None" = None) -> Iterator[tuple[LogFile, bool]]:
    """The files that are named, and those in a folder that's named (then they may turn out not to be logs)."""
    seen = set()
    for p in paths:
        if isinstance(p, LogFile):
            yield p, not p.optional
            continue
        path = Path(p).expanduser()
        if not path.exists():
            raise LogError(f"there's no file called {p}")
        found = sorted(x for x in path.rglob("*") if x.suffix != ".logformat" and x.is_file()) if path.is_dir() else [path]
        if path.is_dir() and not found:
            problems.append(f"there's nothing in {p}")
        for x in found:
            real = os.path.realpath(x)
            if real not in seen:
                seen.add(real)
                yield LogFile(x, zone=zone, formats=formats), not path.is_dir()


def read_logs(paths: Sequence["str | os.PathLike[str] | LogFile"], where: str = "", since: _dt.datetime | None = None, until: _dt.datetime | None = None,
              zone: _dt.tzinfo | None = None, most: int = 200_000, formats: "Sequence[LogFormat] | None" = None) -> Reading:
    """Read logs, whatever kinds they are, into one list in order of time.

    :param paths: files, and folders of them (the log formats in a folder are left out)
    :param where: keep only what fits a filter: ``what = sign-in-failed and address = 203.0.113.*``, ``level >= warn``. Its fields are
        :data:`COLUMNS` and whatever else the logs have
    :param since: keep only what happened then or later (events without a time are left out)
    :param until: keep only what happened before
    :param zone: the time zone of times that don't say theirs (this computer's unless you say)
    :param most: how many events to keep: the latest
    :param formats: formats of your own to read them with, as for :class:`LogFile`
    :raises LogError: a file that's named can't be read. In a folder it's a problem, and the rest are read
    :raises QueryError: the filter can't be read, or names a field that no event has
    """
    orders = {"level": LEVELS}
    fits = _fits(where)
    out = Reading()
    names: dict[str, None] = dict.fromkeys(COLUMNS)
    kept: deque[tuple[_dt.datetime, int, Event]] = deque()
    long_ago = _dt.datetime(1, 1, 2, tzinfo=_dt.timezone.utc)

    def trim(limit: int) -> None:
        nonlocal kept
        if len(kept) > limit:
            kept = deque(sorted(kept, key=lambda x: x[:2]))
            while len(kept) > most:
                kept.popleft()
                out.left_out += 1
    for log, named in _files_in(paths, zone, out.problems, formats):
        last = long_ago                                                # an event without a time stays by the one before it
        try:
            for e in log:
                out.read += 1
                last = e.when or last
                if e.more:
                    names.update(dict.fromkeys(e.more))
                if (since is not None or until is not None) and (e.when is None or since is not None and e.when < since or until is not None and e.when >= until):
                    continue
                if fits(e):
                    kept.append((last, out.read, e))
                    trim(most + most // 4)
        except LogError as e:
            if named and not log.count:
                raise
            out.problems.append(e.message)
            if not log.count:
                continue
        if log.damaged:
            out.problems.append(log.trouble)
        out.files.append(log)
    out.names = list(names)
    if where.strip() and out.read:
        compile_query(where, out.names, orders)                        # now that they're known: a misspelt field is worth saying
    trim(most)
    out.events = [e for _, _, e in sorted(kept, key=lambda x: x[:2])]
    return out


# -------------------------------------------------------------------- printing
def one_line(text: str, width: int = 0) -> str:
    """Text that's safe to print: a log can hold anything, so whatever would move the cursor or change a colour is shown, not done.
    With ``width``, cut to that many letters."""
    out = "".join(c if c.isprintable() else "⏎ " if c == "\n" else " " if c == "\t" else "" if c == "\r" else c.encode("unicode_escape").decode("ascii") for c in text)
    return out if not width or len(out) <= width else out[:width - 1] + "…"


def events_csv(events: Iterable[Event]) -> str:
    """Events as CSV, a row each, with what has no column of its own as JSON in ``more``."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([*COLUMNS, "more"])
    for e in events:
        cells = [e.when.isoformat() if e.when else "", *(getattr(e, c) or "" for c in COLUMNS[1:]), json.dumps(e.more, ensure_ascii=False) if e.more else ""]
        w.writerow([_spreadsheet_safe(c) if isinstance(c, str) else c for c in cells])
    return buf.getvalue()
