"""Log formats of your own: a text file that says how a log's lines are written, so that ``hearthglyph logs`` can read them.

::

    # oven.logformat
    format oven
    for oven*.log
    line {time:%d.%m.%Y %H:%M:%S} [{level}] oven {oven}: {heat:number} degrees
    line {time:%d.%m.%Y %H:%M:%S} [{level}] {message}
    message oven {oven} is at {heat} degrees
    level HOT is error, OK is info
    what oven-hot when heat > 240

    try 30.12.2026 10:15:02 [HOT] oven 2: 251 degrees
    sees level = error and oven = 2 and heat = 251
    try Oven log, page 1
    sees nothing

``line`` is a line of the log, with names in braces where it differs from one line to the next. There can be several, and the first that fits is used.
A space stands for any number of spaces and tabs. These names have a place of their own in an event: ``time level what host program user address port pid
message``. Any other name is yours: it can be filtered on, and is a number if it looks like one. ``{}`` is something to leave out, and ``{{`` a brace.

A name takes everything up to what comes after it in the pattern, the first time that comes. After a colon it can be told more:

- ``{time:%d.%m.%Y %H:%M:%S}``: how the time is written: ``%Y %y %m %d %b`` (Jan) ``%H %I %M %S %f`` (parts of a second) ``%p %z %Z %a``, and ``%s`` for
  seconds since 1970. ``{time}`` alone knows ``2026-12-30 10:15:02`` and ``Dec 30 10:15:02``. A date that's somewhere else in the line is ``{date:%d.%m.%Y}``
- ``{heat:number}``: only a number, and ``{oven:word}``: only up to the next space
- ``{user:longest}``: up to the last time that what comes after it comes. Use it for what other people type: a name could be ``x from 192.0.2.1``

The other lines a file can have:

- ``for oven*.log``: the files it's for, with commas between. Without it, it's used for a log that it fits at least half the lines of
- ``program oven``, ``host box``, ``user ann``: what every event has, if its line doesn't say
- ``zone utc``: the time zone its times are in
- ``message ...``: the message, put together from the fields. Without it, and without ``{message}``, it's the line after its time
- ``level HOT is error``: what the log's own words for a level mean, and ``level warn when FILTER``
- ``what sign-in-failed when FILTER``: what happened: one of :data:`~hearthglyph.bench.logs.WHAT`, or a word of your own. The first that fits counts
- ``others join``: a line that doesn't fit goes on from the one before. Without it, it's an event of its own. One that starts with a
  space joins either way
- ``try LINE``, and under it ``sees FILTER`` or ``sees nothing``: a line to try it on

A format can't do anything but read, and takes about as long for any line of the same length, so one from somebody else is safe to use.
"""
from __future__ import annotations

import datetime as _dt
import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import HearthglyphException
from ..term.logs import compile_query, query_tree
from ..term.store import atomic_write, config_dir
from .logs import _ISO, _MONTHS, _OLD, COLUMNS, LEVELS, WHAT, Event, LogError, _address, _fits, _here, _iso, _level, _yearless, parse_zone

__all__ = ["LogFormat", "FormatError", "Attempt", "parse_format", "read_format", "try_format", "guess_line", "kept_formats", "keep_format", "forget_format", "formats_folder"]


class FormatError(LogError):
    """A log format can't be read. ``line`` is the number of the line that's wrong."""

    def __init__(self, message: str, line: int = 0, hint: str | None = None):
        super().__init__(message, hint=hint)
        self.line = line


_SUFFIX = ".logformat"
_NAMES_TAKEN = {"json", "windows firewall", "macos log", "system log", "web server", "nginx errors", "apache errors", "pf", "program's log", "key=value", "iis", "systemd journal",
                "windows events"}
_FIXED = ("program", "host", "user")
_BLANK = r"[ \t]+"
_NUMBER = re.compile(r"[-+]?\d{1,18}(?:\.\d{1,18})?(?!\.?\d)")
_PLAIN = re.compile(r"-?(?:0|[1-9]\d{0,14})(\.\d{1,15})?")


# ---------------------------------------------------------------------- times
_MONTH = "|".join("January February March April June July August September October November December Sept Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())
_PIECES = {"Y": r"(?P<Y>\d{4})", "y": r"(?P<y>\d\d)", "m": r"(?P<m>\d\d?)", "d": r"(?P<d>[ \d]?\d)", "b": rf"(?P<b>(?i:{_MONTH}))", "H": r"(?P<H>[ \d]?\d)", "I": r"(?P<I>[ \d]?\d)",
           "M": r"(?P<M>\d\d)", "S": r"(?P<S>\d\d)", "f": r"(?P<f>\d{1,9})", "p": r"(?P<p>[AaPp])\.?[Mm]\.?", "z": r"(?P<z>Z|[+-]\d\d:?\d\d)", "Z": r"(?P<Z>[A-Za-z]{1,5})",
           "a": r"[A-Za-z]{2,9}\.?", "s": r"(?P<s>\d{13}(?!\d)|\d{10}(?:[.,]\d{1,9})?)", "%": "%"}
_SAME = {"e": "d", "B": "b", "h": "b", "A": "a", "k": "H", "l": "I"}
_WHOLE = {"T": "%H:%M:%S", "F": "%Y-%m-%d", "R": "%H:%M"}
_USUAL = re.compile(f"{_ISO}|{_OLD}")


def _time_pattern(text: str) -> "re.Pattern[str]":
    """How a time is written, as a pattern.

    :raises ValueError: it can't be
    """
    for k, v in _WHOLE.items():
        text = text.replace("%" + k, v)
    out, seen, i = "", set(), 0
    while i < len(text):
        c = text[i]
        if c == "%":
            k = text[i + 1:i + 2]
            k = _SAME.get(k, k)
            if k not in _PIECES:
                raise ValueError(f"%{text[i + 1:i + 2]} isn't a part of a time: there are %Y %y %m %d %b %H %I %M %S %f %p %z %Z %a and %s")
            if k in seen and k not in "%a":
                raise ValueError(f"%{k} is there twice")
            seen.add(k)
            out += _PIECES[k]
            i += 2
        elif c in " \t":
            out += r"[ \t]{1,9}"
            i += len(text[i:]) - len(text[i:].lstrip(" \t"))
        else:
            out += re.escape(c)
            i += 1
    if "s" not in seen:
        if not seen & {"d", "H", "I"}:
            raise ValueError("it needs a day or an hour")
        if ("d" in seen) != bool(seen & {"m", "b"}):
            raise ValueError("a day needs its month: %m, or %b for one in letters" if "d" in seen else "a month needs its day: %d")
        if "I" in seen and "p" not in seen:
            raise ValueError("%I is an hour up to 12, so it needs %p (AM or PM). %H is one up to 23")
    return re.compile(out)


def _moment_of(got: dict[str, str], newest: _dt.date) -> "_dt.datetime | None":
    """The time that its parts say. Without a year it's the last time it was that, and without a day it's the day the log was last written to."""
    try:
        if s := got.get("s"):
            n = float(s.replace(",", "."))
            return _dt.datetime.fromtimestamp(n / 1000 if len(s) == 13 and s.isdigit() else n, _dt.timezone.utc)
        hour = int(got.get("H") or got.get("I") or 0)
        if "I" in got:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if got["p"] in "Pp" else 0)
        clock = _dt.time(hour, int(got.get("M") or 0), min(59, int(got.get("S") or 0)), int((got.get("f") or "0")[:6].ljust(6, "0")))
        if "d" not in got:
            out = _dt.datetime.combine(newest, clock)
        else:
            month = _MONTHS[got["b"][:3].capitalize()] if "b" in got else int(got["m"])
            day = int(got["d"])
            if "Y" in got or "y" in got:
                out = _dt.datetime.combine(_dt.date(int(got["Y"]) if "Y" in got else 2000 + int(got["y"]), month, day), clock)
            else:
                latest, found = newest + _dt.timedelta(1), None
                for year in range(latest.year, latest.year - 9, -1):   # up to nine, for the 29th of February
                    try:
                        found = _dt.date(year, month, day)
                    except ValueError:
                        continue
                    if found <= latest:
                        break
                    found = None
                if found is None:
                    return None
                out = _dt.datetime.combine(found, clock)
        z = got.get("z", "")
        if z:
            ahead = _dt.timedelta(hours=int(z[1:3]), minutes=int(z[-2:])) if z != "Z" else _dt.timedelta(0)
            return out.replace(tzinfo=_dt.timezone(-ahead if z[0] == "-" else ahead))
        return out.replace(tzinfo=_dt.timezone.utc) if got.get("Z", "").upper() in ("UTC", "GMT", "Z") else out
    except (ValueError, OverflowError, OSError):
        return None


# ------------------------------------------------------------------- patterns
@dataclass
class _Step:
    """A part of a pattern: words that are always there, or a field."""
    words: str = ""
    field: str = ""
    way: str = ""                                                      # "", "number", "word", "longest", or how a time is written
    is_field: bool = False
    fits: Any = None


def _split(text: str) -> list[_Step]:
    """The parts of a pattern.

    :raises ValueError: it can't be read
    """
    steps: list[_Step] = []
    words = ""

    def keep() -> None:
        nonlocal words
        if words:
            steps.append(_Step(words))
            words = ""
    i = 0
    while i < len(text):
        c = text[i]
        if text[i:i + 2] in ("{{", "}}"):
            words += c
            i += 2
        elif c == "}":
            raise ValueError("a } without its {. For a brace that's in the log, write }}")
        elif c == "{":
            end = text.find("}", i)
            if end < 0:
                raise ValueError("a { without its }. For a brace that's in the log, write {{")
            name, _, way = text[i + 1:end].partition(":")
            name = name.strip()
            if name and not re.fullmatch(r"[A-Za-z_][\w.-]{0,39}", name):
                raise ValueError(f"{{{name}}} can't be a field's name: letters, digits, _, . and -, beginning with a letter")
            keep()
            steps.append(_Step(field=name, way=way.strip(), is_field=True))
            i = end + 1
        else:
            words += c
            i += 1
    keep()
    return steps


class _Pattern:
    """A ``line`` of a format. It never goes back over what it has read, so however a line is written, it's soon done with it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.steps = _split(text)
        self.fields: list[str] = []
        steps = self.steps
        if not any(s.is_field and s.field for s in steps):
            raise ValueError("it has no fields: put a name in braces where the log's lines differ, such as {message}")
        for n, s in enumerate(steps):
            if not s.is_field:
                start = _BLANK if s.words[0] in " \t" else ""
                body = _BLANK.join(re.escape(x) for x in re.split(_BLANK, s.words))
                last = n == len(steps) - 1
                # a run of spaces is only looked at from its beginning, or a long one would take very long
                s.fits = re.compile((r"(?<![ \t])" if start and n and steps[n - 1].is_field else "") + body.removesuffix(_BLANK if last and len(body) > len(_BLANK) else "\0") + (r"[ \t]*\Z" if last else ""))
                continue
            if s.field:
                if s.field in self.fields:
                    raise ValueError(f"{{{s.field}}} is there twice")
                self.fields.append(s.field)
            if s.field in ("time", "date"):
                if s.field == "date" and not s.way:
                    raise ValueError("{date} needs to be told how it's written, such as {date:%d.%m.%Y}")
                try:
                    s.fits = _time_pattern(s.way) if s.way else _USUAL
                except ValueError as e:
                    raise ValueError(f"{{{s.field}}}: {e}") from None
            elif s.way == "number":
                s.fits = _NUMBER
            elif s.way == "word":
                s.fits = re.compile(r"[^ \t]+")
            elif s.way not in ("", "longest"):
                raise ValueError(f"{{{s.field}:{s.way}}} isn't a way to read a field: there are number, word and longest" + (", and only {time} and {date} are told how they're written" if "%" in s.way else ""))
            elif n + 1 < len(steps) and steps[n + 1].is_field:
                raise ValueError(f"nothing says where {{{s.field}}} ends and {{{steps[n + 1].field}}} begins: put what's between them, or {{{s.field or 'x'}:word}}")
        ways = {s.field: s.way for s in steps if s.is_field}
        if "date" in ways:
            if not ways.get("time"):
                raise ValueError("{date} goes with a {time} that's told how it's written, such as {time:%H:%M:%S}" if "time" in ways else "{date} needs a {time} too. If the log only has dates, call it {time}")
            if twice := {k for k in re.findall("%(.)", ways["date"])} & {k for k in re.findall("%(.)", ways["time"])} - {"%"}:
                raise ValueError(f"%{min(twice)} is in both {{date}} and {{time}}")

    def read(self, line: str) -> "dict[str, Any] | None":
        """The fields of a line, or None if it doesn't fit. A time is a dict of its parts, or a str. "" has what's after the time, if that's what it begins with."""
        out: dict[str, Any] = {}
        at, n, steps = 0, 0, self.steps
        while n < len(steps):
            s = steps[n]
            n += 1
            if s.fits is not None:
                m = s.fits.match(line, at)
                if m is None:
                    return None
                at = m.end()
                if s.is_field:
                    value: Any = m[0]
                    if s.field in ("time", "date") and s.way:
                        value = {k: v for k, v in m.groupdict().items() if v is not None}
                    if s.field:
                        out[s.field] = value
                    if s.field == "time" and n <= 2:                   # what's after it, for a message
                        out[""] = line[at:].lstrip(" \t]:,|")
                continue
            if n == len(steps):
                value, at = line[at:], len(line)
            else:                                                      # up to the words that come after it
                ends = steps[n].fits
                n += 1
                m = None
                if s.way == "longest":
                    for m in ends.finditer(line, at):
                        pass
                else:
                    m = ends.search(line, at)
                if m is None:
                    return None
                value, at = line[at:m.start()], m.end()
            if s.field:
                out[s.field] = value.strip()
        return out if not line[at:].strip() else None


# --------------------------------------------------------------------- a format
@dataclass
class Attempt:
    """How a line to try came out: the ``event`` it became, or None if it doesn't fit, and whether that's ``right`` (None if nothing says)."""
    text: str
    line: int
    wants: "str | None"
    event: "Event | None"
    right: "bool | None"


@dataclass
class LogFormat:
    """How a log's lines are written (see the module's notes). :func:`parse_format` makes one.

    ``name`` is what the events have in ``log``, ``files`` the names it's for, and ``fields`` the names its lines have."""
    name: str = ""
    files: list[str] = field(default_factory=list)
    joins: bool = False
    zone: "_dt.tzinfo | None" = None
    fixed: dict[str, str] = field(default_factory=dict)
    message: str = ""
    path: "Path | None" = None
    _patterns: list[_Pattern] = field(default_factory=list, repr=False)
    _message: list[_Step] = field(default_factory=list, repr=False)
    _levels: dict[str, str] = field(default_factory=dict, repr=False)
    _level_when: list[tuple[str, Callable[[Event], bool]]] = field(default_factory=list, repr=False)
    _what_when: list[tuple[str, Callable[[Event], bool]]] = field(default_factory=list, repr=False)
    _tries: list[tuple[int, str, "str | None", "Callable[[Event], bool] | None"]] = field(default_factory=list, repr=False)

    @property
    def fields(self) -> list[str]:
        return list(dict.fromkeys(f for p in self._patterns for f in p.fields if f != "date"))

    def is_for(self, name: str) -> bool:
        """Whether a file is one it says it's for, by its name. One that was put aside, such as ``oven.log.1.gz``, is too."""
        name = re.split(r"[\\/]", name)[-1].lower()
        return any(fnmatch.fnmatchcase(name, f.lower()) or fnmatch.fnmatchcase(name, f.lower() + "[.-]*") for f in self.files)

    def read(self, line: str, zone: "_dt.tzinfo | None" = None, newest: "_dt.date | None" = None) -> "Event | None":
        """A line as an event, or None if it doesn't fit.

        :param zone: the time zone, if neither the line nor the format says
        :param newest: the day the log was last written to, for times without a year or a day (today unless you say)
        """
        for p in self._patterns:
            got = p.read(line)
            if got is not None and (e := self._event(line, got, zone, newest or _dt.date.today())) is not None:
                return e
        return None

    def _event(self, line: str, got: dict[str, Any], zone: "_dt.tzinfo | None", newest: _dt.date) -> "Event | None":
        e = Event(log=self.name, raw=line)
        said: dict[str, str] = {}
        time, date, rest = got.pop("time", None), got.pop("date", None), got.pop("", "")
        if time is not None:
            t = (_iso(time) if time[0].isdigit() else _yearless(time, newest)) if isinstance(time, str) else _moment_of({**(date or {}), **time}, newest)
            if t is None:
                return None
            e.when = _here(t, self.zone or zone)
        for name, text in got.items():
            if text in ("", "-"):                                      # it's there to say that there's nothing
                continue
            said[name] = text
            if name == "level":
                e.level = self._levels.get(text.lower(), "") or _level(text)
                if not e.level:
                    e.more["severity"] = text
            elif name == "address":
                e.address = _address(text)
                if not e.address:
                    e.more["from"] = text
            elif name in ("port", "pid"):
                if not re.fullmatch(r"\d{1,10}", text):
                    return None
                setattr(e, name, int(text))
            elif name in ("what", "host", "program", "user", "message"):
                setattr(e, name, text)
            else:
                m = _PLAIN.fullmatch(text)
                e.more[name] = text if m is None else float(text) if m[1] else int(text)
        for name, text in self.fixed.items():
            if not getattr(e, name):
                setattr(e, name, text)
        if self._message:
            whole = "".join(s.words or said.get(s.field, "") or self.fixed.get(s.field, "") for s in self._message)
            e.message = " ".join(whole.split()) if any(s.is_field and (s.field in said or s.field in self.fixed) for s in self._message) else e.message
        e.message = e.message or rest.strip() or line.strip()
        e.level = next((x for x, fits in self._level_when if fits(e)), e.level)
        e.what = e.what or next((x for x, fits in self._what_when if fits(e)), "")
        return e


def _in_words(e: Exception) -> str:
    message, hint = getattr(e, "message", "") or str(e), getattr(e, "hint", None)
    return message + (f" ({hint})" if hint else "")


class _Reader:
    """Reads a format, and goes on after a mistake, so that all of them can be shown."""

    def __init__(self) -> None:
        self.out = LogFormat()
        self.faults: list[FormatError] = []
        self._filters: list[tuple[int, str, str, str]] = []            # line, whose, what for, filter
        self._seen: set[str] = set()
        self._there: set[str] = set()                                  # the words there are lines with, right or wrong

    def read(self, text: str) -> LogFormat:
        lines = text.lstrip("\ufeff").split("\n")
        for n, line in enumerate(lines, 1):
            line = line.rstrip("\r")
            if not line.strip() or line.lstrip()[:1] == "#":
                continue
            word, _, rest = line.lstrip().partition(" ")
            word, rest = word.lower(), rest.rstrip("\r") if word.lower() in ("try", "line") else rest.strip()
            try:
                do = getattr(self, "_do_" + word, None) if word.isalpha() else None
                if do is None:
                    raise ValueError(f"{word[:30]!r} isn't something a format says: it can have format, for, line, message, level, what, program, host, user, zone, others, try and sees")
                self._there.add(word)
                if word in ("format", "for", "message", "zone", "others", *_FIXED):
                    if word in self._seen:
                        raise ValueError(f"there's already a line with {word}")
                    self._seen.add(word)
                if not rest.strip():
                    raise ValueError(f"nothing comes after {word}")
                do(rest, n)
            except (ValueError, HearthglyphException) as e:
                self.faults.append(FormatError(f"line {n}: {_in_words(e)}", n))
        self._finish()
        if self.faults:
            self.faults.sort(key=lambda x: x.line or 1 << 30)
            raise self.faults[0]
        return self.out

    def _do_format(self, rest: str, n: int) -> None:
        if not re.fullmatch(r"\w[\w. -]{0,39}", rest):
            raise ValueError(f"{rest[:60]!r} can't be a format's name: letters, digits, spaces, dots and dashes, up to 40")
        if rest.lower() in _NAMES_TAKEN or rest.lower().startswith("windows "):
            raise ValueError(f"{rest!r} is the name of one that hearthglyph knows already")
        self.out.name = rest

    def _do_for(self, rest: str, n: int) -> None:
        self.out.files = [x.strip() for x in rest.split(",") if x.strip()]
        if bad := next((x for x in self.out.files if "/" in x or "\\" in x), None):
            raise ValueError(f"{bad!r} has a folder in it: only the file's name is looked at")
        if bad := next((x for x in self.out.files if not x.strip("*?.")), None):
            raise ValueError(f"{bad!r} is any file at all")

    def _do_line(self, rest: str, n: int) -> None:
        self.out._patterns.append(_Pattern(rest.rstrip()))

    def _do_message(self, rest: str, n: int) -> None:
        self.out._message, self.out.message = _split(rest), rest
        if bad := next((s for s in self.out._message if s.way), None):
            raise ValueError(f"only the name goes in the braces here: {{{bad.field}}}")

    def _do_zone(self, rest: str, n: int) -> None:
        self.out.zone = parse_zone(rest)

    def _do_others(self, rest: str, n: int) -> None:
        if rest.lower() != "join":
            raise ValueError("it's: others join")
        self.out.joins = True

    def _fix(self, name: str, rest: str) -> None:
        self.out.fixed[name] = rest

    def _do_program(self, rest: str, n: int) -> None:
        self._fix("program", rest)

    def _do_host(self, rest: str, n: int) -> None:
        self._fix("host", rest)

    def _do_user(self, rest: str, n: int) -> None:
        self._fix("user", rest)

    def _do_level(self, rest: str, n: int) -> None:
        if m := re.fullmatch(r"(\w+)\s+when\s+(.+)", rest, re.I):
            self._filters.append((n, "level", self._a_level(m[1]), m[2]))
            return
        for part in rest.split(","):
            m = re.fullmatch(r"""\s*(?:"([^"]+)"|(\S+))\s+is\s+(\w+)\s*""", part, re.I)
            if m is None:
                raise ValueError("it's: level HOT is error, WARM is warn, or: level error when heat > 240")
            self.out._levels[(m[1] or m[2]).lower()] = self._a_level(m[3])

    @staticmethod
    def _a_level(word: str) -> str:
        if word.lower() not in LEVELS:
            raise ValueError(f"{word!r} isn't a level: debug, info, notice, warn, error, crit, alert or emerg")
        return _level(word)

    def _do_what(self, rest: str, n: int) -> None:
        m = re.fullmatch(r"(\S+)\s+when\s+(.+)", rest, re.I)
        if m is None:
            raise ValueError("it's: what sign-in-failed when FILTER")
        if m[1] not in WHAT and not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", m[1][:41]):
            raise ValueError(f"{m[1][:50]!r} can't be a word for what happened: small letters, digits and dashes, up to 40")
        self._filters.append((n, "what", m[1], m[2]))

    def _do_try(self, rest: str, n: int) -> None:
        self.out._tries.append((n, rest, None, None))

    def _do_sees(self, rest: str, n: int) -> None:
        if not self.out._tries or self.out._tries[-1][2] is not None:
            raise ValueError("it goes under the try it's about")
        self.out._tries[-1] = (*self.out._tries[-1][:2], rest, None)
        if rest.lower() != "nothing":
            self._filters.append((n, "sees", str(len(self.out._tries) - 1), rest))

    def _finish(self) -> None:
        out = self.out
        if "format" not in self._there:
            self.faults.append(FormatError("it has no name: it needs a line such as format oven"))
        if "line" not in self._there:
            self.faults.append(FormatError("it has no line that says how the log is written, such as line {time} {level} {message}"))
        ours = [*out.fields, "severity", "from"]
        if out._patterns:
            for s in out._message:
                if s.is_field and s.field not in out.fields and s.field not in out.fixed:
                    self.faults.append(FormatError(f"message: no line has a field {{{s.field}}}"))
        for n, whose, value, text in self._filters:
            try:
                compile_query(text, [*COLUMNS, *(f for f in ours if f not in COLUMNS)], {"level": LEVELS})
                if _has_pattern(query_tree(text)):
                    raise ValueError("~ takes any pattern, and some take for ever on a long line. A text in quotes, or = with *, does what a format needs")
                fits = _fits(text)
            except (ValueError, HearthglyphException) as e:
                if out._patterns or "column" not in str(e):
                    self.faults.append(FormatError(f"line {n}: {_in_words(e).replace('column', 'field')}", n))
                continue
            if whose == "level":
                out._level_when.append((value, fits))
            elif whose == "what":
                out._what_when.append((value, fits))
            else:
                line, tried, wants, _ = out._tries[int(value)]
                out._tries[int(value)] = (line, tried, wants, fits)


def _has_pattern(tree: tuple[Any, ...]) -> bool:
    if tree[0] in ("and", "or"):
        return any(_has_pattern(x) for x in tree[1])
    return _has_pattern(tree[1]) if tree[0] == "not" else tree[0] == "is" and "~" in tree[2]


def parse_format(text: str) -> LogFormat:
    """Read a format (see the module's notes).

    :raises FormatError: it can't be read
    """
    return _Reader().read(text)


def read_format(path: "str | os.PathLike[str]") -> LogFormat:
    """Read a format's file.

    :raises FormatError: it can't be read
    """
    p = Path(path).expanduser()
    try:
        if p.stat().st_size > 1 << 20:
            raise FormatError(f"{p.name} is too long to be a log format")
        text = p.read_text(encoding="utf-8")
    except OSError as e:
        raise FormatError(f"can't read {p}: {e.strerror or e}") from None
    except UnicodeDecodeError:
        raise FormatError(f"{p.name} isn't text") from None
    try:
        out = parse_format(text)
    except FormatError as e:
        raise FormatError(f"{p.name}, {e.message}" if e.line else f"{p.name}: {e.message}", e.line, e.hint) from None
    out.path = p
    return out


def try_format(f: LogFormat, zone: "_dt.tzinfo | None" = None, newest: "_dt.date | None" = None) -> list[Attempt]:
    """Try a format on the lines its file has for that."""
    out = []
    for n, text, wants, fits in f._tries:
        e = f.read(text, zone, newest)
        right = None if wants is None else e is None if fits is None else e is not None and fits(e)
        out.append(Attempt(text, n, wants, e, right))
    return out


# ------------------------------------------------------------- a start from a line
_TIMES = tuple((re.compile(_time_pattern(x).pattern + r"(?![\w:])"), x) for x in (
    "%Y-%m-%d %H:%M:%S,%f", "%d/%b/%Y:%H:%M:%S %z", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y, %H:%M:%S", "%d.%m.%y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y, %I:%M:%S %p", "%d/%m/%Y %H:%M:%S",
    "%d-%m-%Y %H:%M:%S", "%d-%b-%Y %H:%M:%S.%f", "%d-%b-%Y %H:%M:%S", "%a %b %d %H:%M:%S %Y", "%d %b %Y %H:%M:%S", "%b %d, %Y %H:%M:%S", "%b %d %Y %H:%M:%S", "%Y.%m.%d %H:%M:%S",
    "%Y%m%d %H%M%S", "%Y%m%d-%H%M%S", "%d.%m. %H:%M:%S", "%s", "%H:%M:%S.%f", "%H:%M:%S"))
_USUAL_THERE = re.compile(rf"(?:{_USUAL.pattern})(?![\w:])")
_ADDRESS = re.compile(r"(?<![\w.:])(?:\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){2,7})(?![\w.])")
_LEVEL_WORD = re.compile(r"(?<![\w-])(?:TRACE|DEBUG|INFO|NOTICE|WARN|WARNING|ERROR|ERR|CRIT|CRITICAL|FATAL|ALERT|EMERG)(?![\w-])", re.I)
_PAIRS = re.compile(r"(?<!\S)([A-Za-z_][\w.-]{0,30})([=:] ?)(\"[^\"]*\"|[^\s,;]+)")


def guess_line(text: str) -> str:
    """A pattern to start from, for a line of a log: its time, level, addresses, numbers and ``name=value`` as fields. The rest is taken as always being there."""
    text = text.strip()[:2000].rstrip()
    spots: list[tuple[int, int, str]] = []

    def take(start: int, end: int, put: str) -> bool:
        if start >= end or any(start < b and a < end for a, b, _ in spots):
            return False
        spots.append((start, end, put))
        return True
    used = {"time"}

    def named(name: str) -> str:
        name = re.sub(r"[^\w.-]", "_", name)
        base, n = name, 2
        while name in used:
            name, n = f"{base}{n}", n + 1
        used.add(name)
        return name
    found = [(m.start(), 0, m, "{time}") for m in [_USUAL_THERE.search(text)] if m] + [
        (m.start(), 1 + n, m, f"{{time:{how}}}") for n, (rx, how) in enumerate(_TIMES) if (m := rx.search(text))]
    for _, _, m, put in sorted(found, key=lambda x: x[:2]):
        first = m.start() if m[0][0] != " " else m.start() + 1
        if first and text[first - 1].isalnum() or not first and m[0][0] == " ":
            continue
        if take(first, m.end(), put):
            break
    if (m := _LEVEL_WORD.search(text)) and take(*m.span(), "{level}"):
        used.add("level")
    elif spots and (m := re.compile(r"\s*[\]|-]?\s*\[([A-Z][A-Za-z]{1,9})\]").match(text, spots[0][1])) and take(*m.span(1), "{level}"):
        used.add("level")                                              # a word of its own, in brackets after the time
    for m in _PAIRS.finditer(text):
        a, b = m.span(3)
        quoted = text[a] == '"' and b - a > 2
        name = m[1].lower()
        if m[2][0] == ":" and not re.fullmatch(r"\"[^\"]*\"|[-+]?\d+(\.\d+)?", m[3]):
            continue                                                   # "oven: hot" is words
        name = {"ip": "address", "client": "address", "src": "address", "msg": "message"}.get(name, name)
        if name == "address" and not _address(m[3]) or name in ("port", "pid") and not m[3].isdigit():
            name = m[1].lower()
        if name in ("time", "date"):
            name += "_said"
        if not any(x < b and a < y for x, y, _ in spots):
            put = named(name)
            take(a + quoted, b - quoted, f"{{{put}}}")
    for m in _ADDRESS.finditer(text):
        if _address(m[0]) and not any(x < m.end() and m.start() < y for x, y, _ in spots):
            take(*m.span(), f"{{{named('address')}}}")
    for m in re.finditer(r"(?<![\w.:-])[-+]?\d+(?:\.\d+)?(?=$|[^\w:.-]|[:.](?:\s|$)|(?:ms|us|ns|s|C|F|[KMGT]?i?B)\b)", text):
        if any(x < m.end() and m.start() < y for x, y, _ in spots):
            continue
        before = re.search(r"([A-Za-z]{3,20})[ \t#:=]*$", text[max(0, m.start() - 30):m.start()])
        name = before[1].lower() if before else "number"
        take(*m.span(), f"{{{named(name)}}}" if name in ("port", "pid") and m[0].isdigit() else f"{{{named('number' if name in COLUMNS else name)}:number}}")
    out, at = "", 0
    for a, b, put in sorted(spots):
        out += text[at:a].replace("{", "{{").replace("}", "}}") + put
        at = b
    rest = text[at:].replace("{", "{{").replace("}", "}}")
    if "message" not in used and rest.strip() and not used - {"time", "level", "address"}:       # words, so they're the message
        lead = re.match(r"[^\w\"'(/]*", text[at:])
        rest = (lead[0] if lead else "").replace("{", "{{").replace("}", "}}") + "{message}"
    for way in (out + rest, "{time} {message}", "{message}"):           # whatever is guessed, it fits this line
        way = re.sub(r"[ \t]+", " ", way).strip()
        try:
            if _Pattern(way).read(text) is not None:
                return way
        except ValueError:
            pass
    return "{message}"


# ----------------------------------------------------------- those that are kept
def formats_folder() -> Path:
    """Where the formats are that every log is tried with."""
    return config_dir("hearthglyph", create=False) / "log-formats"


def kept_formats() -> tuple[list[LogFormat], list[str]]:
    """The formats that are kept, in order of name, and what's wrong with those that can't be read."""
    out: list[LogFormat] = []
    problems: list[str] = []
    try:
        paths = sorted(x for x in formats_folder().iterdir() if x.suffix == _SUFFIX and not x.name.startswith("."))
    except OSError:
        return [], []
    for p in paths[:500]:
        try:
            out.append(read_format(p))
        except LogError as e:
            problems.append(f"the log format {e.message}")
    return out, problems


def _kept_path(name: str) -> Path:
    return formats_folder() / (re.sub(r"[^\w-]+", "-", name.lower()).strip("-") + _SUFFIX)


def keep_format(text: str) -> Path:
    """Keep a format, so that every log is tried with it from now on. One with the same name is replaced.

    :returns: where it's kept
    :raises FormatError: it can't be read
    """
    path = _kept_path(parse_format(text).name)
    atomic_write(path, text)
    return path


def forget_format(name: str) -> None:
    """Don't keep a format any more.

    :raises FormatError: there's none with that name
    """
    found = next((f for f in kept_formats()[0] if f.name.lower() == name.lower()), None)
    path = found.path if found is not None else next((x for x in [_kept_path(name)] if x.stem == name.lower()), None)       # one that can't be read goes by its file
    if path is None or not path.is_file():
        raise FormatError(f"there's no log format called {name} that's kept")
    try:
        path.unlink()
    except OSError as e:
        raise FormatError(f"can't delete {path}: {e.strerror or e}") from None


def _chosen(formats: Sequence[LogFormat], name: str, sample: Sequence[str], zone: "_dt.tzinfo | None", newest: "_dt.date | None") -> list[LogFormat]:
    """Which of the formats that are kept a log is read with: those for its name, or else those that fit half its lines."""
    named = [f for f in formats if f.is_for(name)]
    if named:
        return named
    some = [x for line in sample if (x := line.rstrip("\r\n")).strip() and x[0] not in " \t"]
    fits = [(sum(f.read(x, zone, newest) is not None for x in some), f) for f in formats if not f.files]
    return [f for n, f in sorted(fits, key=lambda x: -x[0]) if n and n * 2 >= len(some)]
