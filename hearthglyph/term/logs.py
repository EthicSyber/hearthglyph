"""Turn log lines into records you can sort, filter, summarise and export.

Formats it knows (and can recognise on its own with :func:`detect_format`):

* ``combined`` - web server access logs (nginx and Apache, "combined" and "common")
* ``syslog`` - classic syslog lines and RFC 5424 lines, with ``level`` from the priority
* ``json`` - one JSON object per line
* ``logfmt`` - ``key=value`` pairs, with quoted values
* your own, as a regular expression with named groups (:func:`regex_format`)

Filters are written like ``status >= 400 and path ~ "/admin"`` (see :func:`compile_query`).
"""
from __future__ import annotations

import csv
import fnmatch
import io
import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthValueError, StorageError

__all__ = ["LogFormat", "FORMATS", "regex_format", "detect_format", "parse_log", "ParsedLog", "read_log",
           "compile_query", "query_tree", "QueryError", "top_values", "numeric_summary", "per_interval", "time_column",
           "to_csv", "to_json", "row_text", "export"]


# ======================================================================== values
def _number(text: str) -> int | float | None:
    t = text.strip()
    if not t or len(t) > 30:
        return None
    if re.fullmatch(r"[+-]?\d+", t):
        if len(t.lstrip("+-")) > 1 and t.lstrip("+-").startswith("0"):
            return None                       # 007 and zip codes stay text
        return int(t)
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+)([eE][+-]?\d+)?|[+-]?\d+[eE][+-]?\d+", t):
        return float(t)
    return None


def _value(text: str | None) -> Any:
    """A field's text as a number when it is one; ``-`` and empty become None."""
    if text is None or text == "-" or text == "":
        return None
    n = _number(text)
    return text if n is None else n


_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def parse_time(text: Any, year: int | None = None) -> datetime | None:
    """Read a timestamp in the usual log shapes, or return None.

    ISO 8601 (``2024-01-15T10:00:00Z``, with or without ``T``, fractions and offsets), the web
    server shape (``10/Oct/2024:13:55:36 -0700``), the syslog shape (``Oct 11 22:14:15``, in
    ``year`` or this year), and Unix times in seconds or milliseconds (as numbers).
    """
    if isinstance(text, datetime):
        return text
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        v = float(text)
        if 1e9 <= v < 1e10:
            return datetime.fromtimestamp(v, timezone.utc)
        if 1e12 <= v < 1e13:
            return datetime.fromtimestamp(v / 1000, timezone.utc)
        return None
    if not isinstance(text, str):
        return None
    t = text.strip()
    m = re.fullmatch(r"(\d{1,2})/(\w{3})/(\d{4}):(\d\d):(\d\d):(\d\d)(?:\s*([+-]\d{4}))?", t)
    if m and m.group(2).lower() in _MONTHS:
        d, mon, y, H, M, S, off = m.groups()
        tz = None
        if off:
            mins = int(off[1:3]) * 60 + int(off[3:])
            tz = timezone(timedelta(minutes=mins if off[0] == "+" else -mins))
        return datetime(int(y), _MONTHS[mon.lower()], int(d), int(H), int(M), int(S), tzinfo=tz)
    m = re.fullmatch(r"(\w{3})\s+(\d{1,2}) (\d\d):(\d\d):(\d\d)", t)
    if m and m.group(1).lower() in _MONTHS:
        mon, d, H, M, S = m.groups()
        try:
            return datetime(year or datetime.now().year, _MONTHS[mon.lower()], int(d), int(H), int(M), int(S))
        except ValueError:
            return None
    if re.match(r"\d{4}-\d\d-\d\d", t):
        iso = t.replace(" ", "T", 1)
        if iso.endswith(("Z", "z")):
            iso = iso[:-1] + "+00:00"
        iso = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", iso)
        iso = re.sub(r"(\.\d{6})\d+", r"\1", iso)          # nanoseconds: Python keeps microseconds
        m2 = re.match(r"(.*\.)(\d{1,5})((?:[+-]\d\d:\d\d)?)$", iso)
        if m2:                                             # older Pythons want 3 or 6 digits
            iso = m2.group(1) + m2.group(2).ljust(6, "0") + m2.group(3)
        try:
            return datetime.fromisoformat(iso)
        except ValueError:
            return None
    return None


# ======================================================================== formats
@dataclass
class LogFormat:
    """A way of reading lines into records.

    :param name: what it's called (``"combined"``, ``"syslog"``...)
    :param parse: turns one line into a dict, or None if the line isn't in this format
    :param columns: the column order to show (more columns found in the lines are added after)
    """
    name: str
    parse: Callable[[str], "dict[str, Any] | None"]
    columns: list[str] = field(default_factory=list)

    def __repr__(self) -> str:
        return f"LogFormat({self.name!r})"


_COMBINED = re.compile(
    r'(?P<ip>\S+) (?P<ident>\S+) (?P<user>\S+) \[(?P<time>[^\]]+)\] '
    r'"(?P<request>(?:[^"\\]|\\.)*)" (?P<status>\d{3}|-) (?P<bytes>\d+|-)'
    r'(?: "(?P<referrer>(?:[^"\\]|\\.)*)" "(?P<agent>(?:[^"\\]|\\.)*)")?(?P<rest>.*)$')


def _combined(line: str) -> dict[str, Any] | None:
    m = _COMBINED.match(line)
    if not m:
        return None
    g = m.groupdict()
    method = path = protocol = None
    parts = g["request"].split(" ")
    if len(parts) == 3:
        method, path, protocol = parts
    elif len(parts) == 2:
        method, path = parts
    else:
        path = g["request"] or None
    rec = {"time": parse_time(g["time"]) or g["time"], "ip": g["ip"], "user": _value(g["user"]),
           "method": method, "path": path, "protocol": protocol, "status": _value(g["status"]),
           "bytes": _value(g["bytes"]), "referrer": _value(g["referrer"]), "agent": _value(g["agent"])}
    if g["rest"].strip():
        rec["extra"] = g["rest"].strip()
    return rec


_SEVERITY = ["emerg", "alert", "crit", "error", "warn", "notice", "info", "debug"]
_SYSLOG_OLD = re.compile(
    r"(?:<(?P<pri>\d{1,3})>)?(?P<time>\w{3} [ \d]\d \d\d:\d\d:\d\d|\d{4}-\d\d-\d\dT\S+) (?P<host>\S+) "
    r"(?P<app>[^\s:\[]+)(?:\[(?P<pid>\d+)\])?: ?(?P<message>.*)$")
_SYSLOG_NEW = re.compile(
    r"<(?P<pri>\d{1,3})>1 (?P<time>\S+) (?P<host>\S+) (?P<app>\S+) (?P<pid>\S+) (?P<msgid>\S+) "
    r"(?P<data>-|(?:\[(?:[^\]\\]|\\.)*\])+) ?(?P<message>.*)$")


def _syslog(line: str) -> dict[str, Any] | None:
    m = _SYSLOG_NEW.match(line) or _SYSLOG_OLD.match(line)
    if not m:
        return None
    g = m.groupdict()
    rec: dict[str, Any] = {"time": parse_time(g["time"]) or g["time"], "host": g["host"],
                           "app": _value(g["app"]), "pid": _value(g.get("pid")), "level": None,
                           "message": g["message"].removeprefix("\ufeff")}
    if g.get("pri"):
        pri = int(g["pri"])
        rec["facility"] = pri // 8
        rec["level"] = _SEVERITY[pri % 8]
    if g.get("data") not in (None, "-"):
        rec["data"] = g["data"]
    return rec


def _json(line: str) -> dict[str, Any] | None:
    s = line.strip()
    if not s.startswith("{"):
        return None
    try:
        obj = json.loads(s)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    rec: dict[str, Any] = {}
    for k, v in obj.items():
        if isinstance(v, (dict, list)):
            v = json.dumps(v, ensure_ascii=False, separators=(", ", ": "))
        rec[str(k)] = v
    for k in ("time", "timestamp", "ts", "@timestamp", "datetime", "date"):
        if k in rec:
            t = parse_time(rec[k])
            if t is not None:
                rec[k] = t
            break
    return rec


_PAIR = re.compile(r'(?<![\w.\-/@])([\w.\-/@]+)=("(?:[^"\\]|\\.)*"|\'[^\']*\'|[^\s"]*)')


def _logfmt(line: str) -> dict[str, Any] | None:
    pairs = list(_PAIR.finditer(line))
    if len(pairs) < 2:
        return None
    rec: dict[str, Any] = {}
    leftover = []
    last = 0
    for m in pairs:
        if m.start() > 0 and not line[m.start() - 1].isspace() or not re.match(r"[A-Za-z_@]", m.group(1)):
            continue                                   # "a=b=c", "x?a=b" or "7=b": not a pair of its own
        leftover.append(line[last:m.start()])
        last = m.end()
        k, v = m.group(1), m.group(2)
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
            if '"' in m.group(2)[:1]:
                v = v.replace('\\"', '"').replace("\\\\", "\\")
            rec[k] = v
        else:
            rec[k] = _value(v)
    if len(rec) < 2:
        return None
    leftover.append(line[last:])
    rest = " ".join(p.strip() for p in leftover if p.strip())
    if rest:
        if len(rest) > len(line) / 2:                  # mostly prose with a stray "a=b": not logfmt
            return None
        rec.setdefault("message", rest)
    for k in ("time", "ts", "timestamp", "t"):
        if k in rec:
            t = parse_time(rec[k])
            if t is not None:
                rec[k] = t
            break
    return rec


def regex_format(pattern: "str | re.Pattern[str]", name: str = "regex") -> LogFormat:
    """A format from a regular expression with named groups: each group becomes a column.

    Numbers become numbers, ``-`` becomes empty, and a group called ``time`` (or ``timestamp``)
    is read as a time when it looks like one.

    :raises HearthValueError: if the pattern doesn't compile or has no named groups
    """
    try:
        rx = re.compile(pattern) if isinstance(pattern, str) else pattern
    except re.error as e:
        raise HearthValueError(f"that pattern doesn't work: {e}", cause=e, value=pattern) from e
    names = list(rx.groupindex)
    if not names:
        raise HearthValueError("the pattern needs named groups, like (?P<status>\\d+)", value=rx.pattern)

    def parse(line: str) -> dict[str, Any] | None:
        m = rx.search(line)
        if not m:
            return None
        rec = {k: _value(v) for k, v in m.groupdict().items()}
        for k in ("time", "timestamp"):
            if isinstance(rec.get(k), str):
                rec[k] = parse_time(rec[k]) or rec[k]
        return rec
    return LogFormat(name, parse, names)


FORMATS: dict[str, LogFormat] = {
    "json": LogFormat("json", _json),
    "combined": LogFormat("combined", _combined, ["time", "ip", "method", "path", "status", "bytes", "referrer",
                                                  "agent", "user", "protocol"]),
    "syslog": LogFormat("syslog", _syslog, ["time", "host", "app", "pid", "level", "message"]),
    "logfmt": LogFormat("logfmt", _logfmt),
}


def _as_format(fmt: "LogFormat | str | re.Pattern[str]") -> LogFormat:
    if isinstance(fmt, LogFormat):
        return fmt
    if isinstance(fmt, re.Pattern):
        return regex_format(fmt)
    if fmt in FORMATS:
        return FORMATS[fmt]
    if "(?P<" in fmt:
        return regex_format(fmt)
    raise HearthValueError(f"no log format called {fmt!r}", value=fmt,
                           hint=f"one of {sorted(FORMATS)}, or a regex with named groups")


def detect_format(lines: Iterable[str], formats: "Iterable[LogFormat] | None" = None,
                  sample: int = 200) -> LogFormat | None:
    """The format that reads the most of the first ``sample`` non-blank lines (at least half of
    them), or None if nothing fits."""
    taken = []
    for ln in lines:
        if ln.strip():
            taken.append(ln.rstrip("\r\n"))
            if len(taken) >= sample:
                break
    if not taken:
        return None
    best, best_n = None, 0
    for f in (list(formats) if formats is not None else FORMATS.values()):
        n = sum(1 for ln in taken if f.parse(ln) is not None)
        if n > best_n:
            best, best_n = f, n
    return best if best_n * 2 >= len(taken) else None


@dataclass
class ParsedLog:
    """Lines read into records (made by :func:`parse_log`).

    :ivar format: the format used (None when nothing fitted, so every line is a ``message``)
    :ivar columns: every column, in a sensible order
    :ivar rows: one dict per line, each with every column (missing ones are None)
    :ivar unparsed: how many lines didn't fit the format (kept as ``message``)
    """
    format: LogFormat | None
    columns: list[str]
    rows: list[dict[str, Any]]
    unparsed: int = 0

    def __iter__(self):                                 # names, rows = parse_log(...)
        return iter((self.columns, self.rows))


def parse_log(lines: "Iterable[str] | str", fmt: "LogFormat | str | re.Pattern[str] | None" = None) -> ParsedLog:
    """Read log lines into records.

    :param lines: the lines, or the whole text
    :param fmt: a format name, a :class:`LogFormat`, or a regex with named groups; worked out
        from the lines when not given
    :raises HearthValueError: for an unknown format name or a bad pattern

    Blank lines are skipped. A line that doesn't fit is kept, with its text in ``message``, so
    nothing goes missing. Every row also has ``line``, its line number.
    """
    if isinstance(lines, str):
        lines = lines.splitlines()
    lines = [ln.rstrip("\r\n") for ln in lines]
    form = _as_format(fmt) if fmt is not None else detect_format(lines)
    order: dict[str, None] = {"line": None}
    if form:
        order.update(dict.fromkeys(form.columns))
    rows: list[dict[str, Any]] = []
    bad = 0
    for i, ln in enumerate(lines, 1):
        if not ln.strip():
            continue
        rec = form.parse(ln) if form else None
        if rec is None:
            bad += form is not None
            rec = {"message": ln}
        for k in rec:
            if k not in order:
                order[k] = None
        rec["line"] = i
        rows.append(rec)
    names = list(order)
    for r in rows:
        for n in names:
            r.setdefault(n, None)
    return ParsedLog(form, names, rows, bad)


def read_log(path: "str | os.PathLike[str]", fmt: "LogFormat | str | re.Pattern[str] | None" = None, *,
             limit: int | None = None) -> ParsedLog:
    """:func:`parse_log` for a file (``.gz`` files are read compressed).

    :param limit: read only the last this-many lines
    :raises StorageError: if it can't be read
    """
    p = Path(path)
    try:
        if p.suffix == ".gz":
            import gzip
            with gzip.open(p, "rt", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        else:
            text = p.read_text("utf-8", errors="replace")
    except OSError as e:
        raise StorageError(f"couldn't read {p}", cause=e, hint=str(e)) from e
    lines = text.splitlines()
    if limit is not None:
        lines = lines[-limit:]
    return parse_log(lines, fmt)


# ======================================================================== filters
class QueryError(HearthValueError):
    """A filter that can't be read. ``position`` says where (0-based)."""

    @property
    def position(self) -> int:
        return self.context.get("position", 0)


_TOKEN = re.compile(r"""\s*(?:
      (?P<lp>\() | (?P<rp>\))
    | (?P<op>==|!=|>=|<=|!~|=|<|>|~)
    | (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
    | (?P<word>[^\s()=!<>~"']+)
    )""", re.X)
_KEYWORDS = {"and", "or", "not"}


def _tokens(text: str) -> list[tuple[str, Any, int]]:
    out = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            ch = text[pos:].lstrip()[:1]
            at = len(text) - len(text[pos:].lstrip())
            if ch in "\"'":
                raise QueryError("a quote isn't closed", position=at, hint=f"add the closing {ch}")
            raise QueryError(f"can't read {ch!r} here", position=at)
        kind = m.lastgroup
        start = m.start(kind)                                    # type: ignore[arg-type]
        val: Any = m.group(kind)                                 # type: ignore[arg-type]
        if kind == "str":
            val = re.sub(r"\\(.)", r"\1", val[1:-1])
        elif kind == "word" and val.lower() in _KEYWORDS:
            kind, val = val.lower(), val.lower()
        out.append((kind, val, start))
        pos = m.end()
    return out


def _cmp_value(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        n = _number(v)
        if n is not None:
            return n
    return v


def _compare(cell: Any, op: str, want: Any, want_text: str, rx: "re.Pattern[str] | None") -> bool:
    if op in ("~", "!~"):
        found = cell is not None and rx.search(_text(cell)) is not None      # type: ignore[union-attr]
        return found if op == "~" else not found
    if cell is None:
        empty = want_text.lower() in ("", "null", "none", "-")
        return empty if op in ("=", "==") else (op == "!=" and not empty)
    if isinstance(cell, datetime):
        t = parse_time(want_text)
        if t is None:
            return op == "!=" if op in ("=", "==", "!=") else False
        if (cell.tzinfo is None) != (t.tzinfo is None):
            t = t.replace(tzinfo=cell.tzinfo)
        a, b = cell, t
    else:
        a, b = _cmp_value(cell), want
        if not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
            a, b = _text(cell).lower(), want_text.lower()
            if op in ("=", "==", "!=") and any(c in b for c in "*?["):
                hit = fnmatch.fnmatchcase(a, b)
                return hit if op != "!=" else not hit
    if op in ("=", "=="):
        return a == b
    if op == "!=":
        return a != b
    try:
        return {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op]
    except TypeError:
        return False


def _text(v: Any) -> str:
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _by_rank(col: str, op: str, want: int, ranks: "Mapping[str, int]") -> Callable[[dict[str, Any]], bool]:
    """Compare a column whose words have an order. A word that isn't one of them doesn't match, except with ``!=``."""
    def fits(row: dict[str, Any]) -> bool:
        cell = _get(row, col)
        have = None if cell is None else ranks.get(_text(cell).lower())
        if have is None:
            return op == "!=" and cell is not None
        return {"=": have == want, "==": have == want, "!=": have != want,
                "<": have < want, "<=": have <= want, ">": have > want, ">=": have >= want}[op]
    return fits


def compile_query(text: str, columns: "Sequence[str] | None" = None,
                  orders: "Mapping[str, Mapping[str, int]] | None" = None) -> Callable[[dict[str, Any]], bool]:
    """Turn a filter into a function that says whether a row matches.

    * ``status >= 400`` - compare a column (``=`` ``!=`` ``<`` ``<=`` ``>`` ``>=``); numbers
      compare as numbers, times as times, everything else as text ignoring case
    * ``path = /admin*`` - ``*`` and ``?`` match anything in an ``=`` or ``!=``
    * ``agent ~ "bot|crawl"`` - a regular expression (ignoring case); ``!~`` for "doesn't match"
    * ``timeout`` or ``"read timeout"`` on its own - that text anywhere in the row
    * ``and``, ``or``, ``not`` and brackets; two terms side by side mean ``and``

    Column names ignore case, unless two are the same without it. Rows without a value for a column don't match a comparison
    (except ``!=``). An empty filter matches everything.

    :param columns: the column names, so a misspelt one is reported instead of matching nothing
    :param orders: columns whose words have an order, each with its words (in lower case) and their
        places in it: ``{"level": {"info": 0, "warn": 1, "error": 2}}`` lets ``level >= warn`` work.
        Two words with the same place are the same
    :raises QueryError: if the filter can't be read (``position`` says where)
    """
    return _fitting(query_tree(text, columns, orders), orders)


def query_tree(text: str, columns: "Sequence[str] | None" = None, orders: "Mapping[str, Mapping[str, int]] | None" = None) -> tuple[Any, ...]:
    """A filter as a tree, for something other than rows in memory to work from, such as a database.

    Each part is ``("all",)``, ``("and", parts)``, ``("or", parts)``, ``("not", part)``, ``("has", text)`` for text on its own, or
    ``("is", column, op, value, quoted)`` for a comparison. The parameters and what's raised are as for :func:`compile_query`.
    """
    toks = _tokens(text)
    lookup = {c.lower(): c for c in reversed(columns)} | {c: c for c in columns} if columns is not None else None
    i = 0

    def peek(k: int = 0):
        return toks[i + k] if i + k < len(toks) else (None, None, len(text))

    def take():
        nonlocal i
        t = peek()
        i += 1
        return t

    def column(name: str, at: int) -> str:
        if lookup is None:
            return name
        if name in lookup or name.lower() in lookup:                   # just as it's written, or the first whatever its capitals
            return lookup.get(name) or lookup[name.lower()]
        import difflib
        near = list(dict.fromkeys(lookup[c] for c in difflib.get_close_matches(name.lower(), [c.lower() for c in columns or ()], n=3, cutoff=0.6)))
        raise QueryError(f"there's no column called {name!r}", position=at,
                         hint=f"did you mean {', '.join(near)}?" if near else f"columns: {', '.join(columns or ())}")

    def atom() -> tuple[Any, ...]:
        kind, val, at = peek()
        if kind == "lp":
            take()
            inner = either()
            if peek()[0] != "rp":
                raise QueryError("a bracket isn't closed", position=peek()[2], hint="add a )")
            take()
            return inner
        if kind == "not":
            take()
            if peek()[0] is None:
                raise QueryError("'not' needs something after it", position=at)
            return ("not", atom())
        if kind in ("word", "str") and peek(1)[0] == "op":
            take()
            _, op, op_at = take()
            vk, want_text, vat = take()
            if vk not in ("word", "str"):
                raise QueryError(f"{op!r} needs a value after it", position=vat if vk else op_at)
            col = column(val, at)
            ranks = orders.get(col) if orders else None
            if ranks and op in ("<", "<=", ">", ">=") and want_text.lower() not in ranks:
                raise QueryError(f"{want_text!r} isn't one of {col}'s words", position=vat,
                                 hint=", ".join({n: w for w, n in reversed(ranks.items())}[n] for n in sorted(set(ranks.values()))))
            if op in ("~", "!~"):
                try:
                    re.compile(want_text, re.I)
                except re.error as e:
                    raise QueryError(f"that pattern doesn't work: {e}", position=vat, cause=e) from e
            return ("is", col, op, want_text, vk == "str")
        if kind in ("word", "str"):
            take()
            return ("has", val)
        if kind is None:
            raise QueryError("the filter stops too soon", position=at)
        if kind == "op":
            raise QueryError(f"{val!r} needs a column name before it", position=at)
        if kind == "rp":
            raise QueryError("there's a ) without a (", position=at)
        raise QueryError(f"'{val}' needs something on each side", position=at)

    def both() -> tuple[Any, ...]:
        parts = [atom()]
        while True:
            kind = peek()[0]
            if kind == "and":
                take()
                parts.append(atom())
            elif kind in ("word", "str", "lp", "not"):
                parts.append(atom())
            else:
                break
        return parts[0] if len(parts) == 1 else ("and", parts)

    def either() -> tuple[Any, ...]:
        parts = [both()]
        while peek()[0] == "or":
            take()
            parts.append(both())
        return parts[0] if len(parts) == 1 else ("or", parts)

    if not toks:
        return ("all",)
    tree = either()
    if i < len(toks):
        kind, val, at = toks[i]
        raise QueryError("there's a ) without a (" if kind == "rp" else f"didn't expect {val!r} here", position=at)
    return tree


def _fitting(tree: tuple[Any, ...], orders: "Mapping[str, Mapping[str, int]] | None") -> Callable[[dict[str, Any]], bool]:
    """What says whether a row fits a filter's tree."""
    kind = tree[0]
    if kind == "all":
        return lambda r: True
    if kind in ("and", "or"):
        parts = [_fitting(x, orders) for x in tree[1]]
        return (lambda r: all(p(r) for p in parts)) if kind == "and" else (lambda r: any(p(r) for p in parts))
    if kind == "not":
        inner = _fitting(tree[1], orders)
        return lambda r: not inner(r)
    if kind == "has":
        needle = tree[1].lower()
        return lambda r: any(v is not None and needle in _text(v).lower() for v in r.values())
    _, col, op, want_text, quoted = tree
    ranks = orders.get(col) if orders else None
    if ranks and op not in ("~", "!~") and want_text.lower() in ranks:
        return _by_rank(col, op, ranks[want_text.lower()], ranks)
    want = want_text if quoted else _cmp_value(want_text)
    rx = re.compile(want_text, re.I) if op in ("~", "!~") else None
    return lambda r: _compare(_get(r, col), op, want, want_text, rx)


def _get(row: Any, col: str) -> Any:
    if isinstance(row, dict):
        return row.get(col)
    return getattr(row, col, None)


# ======================================================================== summaries
def top_values(rows: Iterable[dict[str, Any]], column: str, n: int = 10) -> list[tuple[Any, int]]:
    """The ``n`` most common values of a column, with how often each appears (empty ones left out)."""
    c = Counter(v for v in (_get(r, column) for r in rows) if v is not None and v != "")
    return c.most_common(n)


def numeric_summary(rows: Iterable[dict[str, Any]], column: str) -> dict[str, float] | None:
    """``count``, ``sum``, ``min``, ``max``, ``mean``, ``median`` and ``p95`` of a column's numbers,
    or None if it has none."""
    vals = sorted(float(v) for v in (_get(r, column) for r in rows)
                  if isinstance(v, (int, float)) and not isinstance(v, bool) and not math.isnan(v))
    if not vals:
        return None

    def pct(p: float) -> float:
        k = (len(vals) - 1) * p
        lo = math.floor(k)
        hi = min(lo + 1, len(vals) - 1)
        return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)
    total = math.fsum(vals)
    return {"count": len(vals), "sum": total, "min": vals[0], "max": vals[-1], "mean": total / len(vals),
            "median": pct(0.5), "p95": pct(0.95)}


def time_column(columns: Sequence[str], rows: Sequence[dict[str, Any]]) -> str | None:
    """The first column holding times, or None."""
    for c in columns:
        for r in rows[:50]:
            v = _get(r, c)
            if v is not None:
                if isinstance(v, datetime):
                    return c
                break
    return None


def per_interval(rows: Iterable[dict[str, Any]], column: str, seconds: float = 60,
                 max_buckets: int = 10_000) -> list[tuple[datetime, int]]:
    """How many rows fall in each ``seconds``-long slot of a time column (events per minute,
    by default), oldest first, with empty slots included.

    :raises HearthValueError: if ``seconds`` isn't positive
    """
    if seconds <= 0:
        raise HearthValueError("seconds must be positive", value=seconds)
    counts: Counter[float] = Counter()
    tz = None
    for r in rows:
        t = _get(r, column)
        if isinstance(t, datetime):
            if tz is None:
                tz = t.tzinfo
            ts = t.timestamp() if t.tzinfo else t.replace(tzinfo=timezone.utc).timestamp()
            counts[math.floor(ts / seconds) * seconds] += 1
    if not counts:
        return []
    first, last = min(counts), max(counts)
    step = seconds
    if (last - first) / step + 1 > max_buckets:              # too many slots: widen them
        step = seconds * math.ceil((last - first) / seconds / (max_buckets - 1))
        regrouped: Counter[float] = Counter()
        for k, v in counts.items():
            regrouped[first + math.floor((k - first) / step) * step] += v
        counts = regrouped
        last = max(counts)

    def when(ts: float) -> datetime:
        d = datetime.fromtimestamp(ts, timezone.utc)
        return d.astimezone(tz) if tz else d.replace(tzinfo=None)
    out = []
    k = first
    while k <= last + 1e-9:
        out.append((when(k), counts.get(k, 0)))
        k += step
    return out


# ======================================================================== export
def _plain(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def row_text(row: dict[str, Any], columns: Sequence[str], sep: str = "\t") -> str:
    """One row as text (tab-separated by default), for copying."""
    return sep.join("" if row.get(c) is None else _text(row.get(c)) for c in columns)


def to_csv(rows: Iterable[dict[str, Any]], columns: Sequence[str]) -> str:
    """Rows as CSV text, with a header line. Times are written in ISO 8601."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow(["" if r.get(c) is None else _plain(r.get(c)) for c in columns])
    return buf.getvalue()


def to_json(rows: Iterable[dict[str, Any]], columns: "Sequence[str] | None" = None, lines: bool = False) -> str:
    """Rows as a JSON list, or as JSON Lines (one object per line) with ``lines=True``."""
    picked = [{c: _plain(r.get(c)) for c in columns} if columns is not None else
              {k: _plain(v) for k, v in r.items()} for r in rows]
    if lines:
        return "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in picked)
    return json.dumps(picked, ensure_ascii=False, indent=2) + "\n"


def export(rows: Iterable[dict[str, Any]], columns: Sequence[str], path: "str | os.PathLike[str]") -> Path:
    """Write rows to a file: ``.json`` is a JSON list, ``.jsonl``/``.ndjson`` JSON Lines,
    anything else CSV. Returns the path.

    :raises StorageError: if it can't be written
    """
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".json":
        text = to_json(rows, columns)
    elif suffix in (".jsonl", ".ndjson"):
        text = to_json(rows, columns, lines=True)
    else:
        text = to_csv(rows, columns)
    try:
        p.write_text(text, "utf-8", newline="")
    except OSError as e:
        raise StorageError(f"couldn't write {p}", cause=e, hint=str(e)) from e
    return p
