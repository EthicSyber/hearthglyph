"""Searching events: how many there are of each kind, a chart of when they were, and searches that are kept by name.

::

    for (user, address), n in count_by(events, ["user", "address"]).most_common(10):
        print(n, user, address)
    with LogStore() as store:
        for when, n in store.over_time("what = sign-in-failed").bars:
            print(when, "#" * n)
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Sequence

from ..term.logs import QueryError, _cmp_value, compile_query, parse_time, query_tree
from ..term.store import Store, data_dir
from .firewall import _spreadsheet_safe
from .logs import COLUMNS, LEVELS, Event, LogError

__all__ = ["count_by", "over_time", "OverTime", "parse_step", "Search", "SEARCHES", "saved_searches", "find_search", "save_search", "forget_search", "fields_in", "narrowed", "counts_csv", "as_sql"]

ORDERS = {"level": LEVELS}
_EPOCH = _dt.datetime(1970, 1, 1)


# ------------------------------------------------------------ a filter for a database
_WORDS = ("level", "what", "host", "program", "user", "address", "message", "log")
_NUMBERS = ("port", "pid")
_TIME_TEXT = ("0000-00-00 00:00:00.000000+00:00:00", "0000-00-00 00:00:00.000000-00:00:00", "0000-00-00 00:00:00+00:00:00", "0000-00-00 00:00:00-00:00:00")


def _like(text: str) -> str:
    """A LIKE pattern for text anywhere. sqlite only knows capitals from A to Z, so any other letter can be anything."""
    text = re.sub(r"([\\%_])", r"\\\1", text[:2000])
    return "%" + re.sub(r"[^\x01-\x7f]+", "%", text) + "%"


def _in_more(text: str) -> tuple[str, list[Any]]:
    """Whether a text is in the fields that have no column, which are JSON."""
    return "more LIKE ? ESCAPE '\\'", [_like(json.dumps(text[:2000], ensure_ascii=False)[1:-1])]


def as_sql(tree: tuple[Any, ...]) -> tuple[str, list[Any], bool]:
    """A filter's tree as a test for the store's table: the SQL, its values, and whether it's exact. If it isn't, it lets through all that
    fits and some that doesn't, so that what comes out must still be tried with the filter itself."""
    kind = tree[0]
    if kind == "all":
        return "1", [], True
    if kind in ("and", "or"):
        parts = [as_sql(x) for x in tree[1]]
        return "(" + f" {kind.upper()} ".join(p[0] for p in parts) + ")", [v for p in parts for v in p[1]], all(p[2] for p in parts)
    if kind == "not":
        sql, values, exact = as_sql(tree[1])
        return (f"NOT {sql}", values, True) if exact else ("1", [], False)
    if kind == "has":
        return _has(tree[1])
    _, col, op, want, quoted = tree
    sql, values, exact = _is(col, "=" if op == "==" else op, want, quoted)
    return (sql if sql == "1" else f"coalesce({sql}, 0)"), values, exact


def _has(text: str) -> tuple[str, list[Any], bool]:
    needle = text.lower()
    tests, values = [f"{c} LIKE ? ESCAPE '\\'" for c in _WORDS], [_like(needle)] * len(_WORDS)
    in_more, more = _in_more(needle)
    tests.append(in_more)
    values += more
    if re.sub(r"\d", "0", needle) and any(re.sub(r"\d", "0", needle) in x for x in _TIME_TEXT):
        return "1", [], False                                          # it can be part of a time
    if needle.isdigit():
        tests += [f"CAST({c} AS TEXT) LIKE ?" for c in _NUMBERS]
        values += [_like(needle)] * 2
    if re.fullmatch(r"[\d.e+\-]+", needle):                            # a number can be written in more than one way
        tests.append("more LIKE '%.%'")
    if re.search(r"['\[\]{}]|, |none", needle) or needle in "none":                   # so can a list
        tests.append("more LIKE '%[%' OR more LIKE '%{%{%'")
    return "(" + " OR ".join(f"coalesce({x}, 0)" for x in tests) + ")", values, False


def _is(col: str, op: str, want: str, quoted: bool) -> tuple[str, list[Any], bool]:
    anything: tuple[str, list[Any], bool] = ("1", [], False)
    low = want.lower()
    number = _cmp_value(want)
    numeric = isinstance(number, (int, float))
    empty = low in ("", "null", "none", "-")
    if col == "time":
        t = parse_time(want)
        if t is None or op not in ("=", "<", "<=", ">", ">="):
            return anything
        # one that doesn't say its zone is in that of what it's compared with, so there's a day to spare on each side
        n = int(((t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)) - _EPOCH.replace(tzinfo=_dt.timezone.utc)).total_seconds() * 1e6)
        day = 86_400_000_000
        if abs(n) > 1 << 61 or empty:
            return anything
        return ("time >= ?", [n - day], False) if op[0] == ">" else ("time <= ?", [n + day], False) if op[0] == "<" else ("time BETWEEN ? AND ?", [n - day, n + day], False)
    if col == "level" and low in LEVELS and op not in ("~", "!~"):
        at = LEVELS[low]
        same = {"=": lambda n: n == at, "!=": lambda n: n == at, "<": lambda n: n < at, "<=": lambda n: n <= at, ">": lambda n: n > at, ">=": lambda n: n >= at}[op]
        words = [w for w, n in LEVELS.items() if same(n)]
        marks = ", ".join("?" * len(words))
        return (f"(level IS NOT NULL AND level NOT IN ({marks}))" if op == "!=" else f"level IN ({marks})"), words, True
    if col in _NUMBERS:
        if op in ("~", "!~") or not numeric or quoted or abs(number) > 1 << 53 or number != number:
            return anything
        return (f"({col} IS NULL OR {col} <> ?)" if op == "!=" else f"{col} {op} ?"), [number], True
    if op in ("~", "!~"):
        return anything if op == "!~" else (f"{col} IS NOT NULL", [], False) if col in _WORDS else _there(col)
    if op not in ("=", "!=") or empty:
        return anything if col in _WORDS or op == "!=" or empty else _there(col)
    if col in _WORDS:
        if numeric or "[" in low:
            return anything
        if not low.isascii() or "\0" in low or len(low) > 2000:
            return (f"{col} LIKE ? ESCAPE '\\'", [_like(low)], False) if op == "=" and not any(c in low for c in "*?") else anything
        if any(c in low for c in "*?"):
            pattern = re.sub(r"([\\%_])", r"\\\1", low).replace("*", "%").replace("?", "_")
            test = f"{col} LIKE ? ESCAPE '\\'"
            return (test if op == "=" else f"({col} IS NULL OR NOT {test})"), [pattern], True
        return (f"{col} = ? COLLATE NOCASE" if op == "=" else f"({col} IS NULL OR {col} <> ? COLLATE NOCASE)"), [low], True
    if op == "!=":
        return anything
    there, values, _ = _there(col)
    if numeric or any(c in low for c in "*?[]{}'\""):
        return there, values, False
    test, more = _in_more(low)
    return f"({there} AND {test})", values + more, False


def _there(col: str) -> tuple[str, list[Any], bool]:
    test, values = _in_more(col)
    return test, values, False


# ----------------------------------------------------------------- how many of each
def count_by(events: Iterable[Event], fields: Sequence[str]) -> "Counter[tuple[Any, ...]]":
    """How many events there are with each value of a field, or of several together. A value is None where an event doesn't say.

    :param fields: names from :data:`~hearthglyph.bench.logs.COLUMNS`, or of what the logs had besides
    """
    out: Counter[tuple[Any, ...]] = Counter()
    for e in events:
        row = e.row()
        out[tuple(_plain(row.get(f)) for f in fields)] += 1
    return out


def _plain(v: Any) -> Any:
    return v if isinstance(v, (str, int, float, _dt.datetime, type(None))) else json.dumps(v, ensure_ascii=False, default=str)


# ------------------------------------------------------------------- when they were
_STEPS = (1, 5, 10, 30, 60, 300, 600, 1800, 3600, 10_800, 21_600, 43_200, 86_400, 604_800)
_STEP_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86_400, "w": 604_800}
_MOST_BARS = 10_000


def parse_step(text: str) -> int:
    """How long a bar of a chart is, in seconds: ``30s``, ``5m``, ``1h``, ``1d`` or ``1w``.

    :raises LogError: it can't be read
    """
    m = re.fullmatch(r"(\d{1,5}) ?([smhdw])", text.strip().lower())
    if not m or not int(m[1]):
        raise LogError(f"can't read {text!r} as how long a bar is", hint="30s, 5m, 1h, 1d or 1w")
    return int(m[1]) * _STEP_UNITS[m[2]]


@dataclass
class OverTime:
    """How many events there were in each stretch of time. ``bars`` has each one's beginning and count, the empty ones too, ``step`` how many
    seconds each is, and ``without`` counts the events that don't say when."""
    bars: list[tuple[_dt.datetime, int]] = field(default_factory=list)
    step: int = 0
    without: int = 0


def over_time(times: "Iterable[_dt.datetime | None]", step: int = 0, most: int = 48) -> OverTime:
    """Count events over time, by this computer's clock: a day is from midnight to midnight, and a week starts on Monday.

    :param times: when each was
    :param step: seconds in a bar (as many as fit in ``most`` bars unless you say)
    :param most: how many bars there are at most, if there's no ``step``
    :raises LogError: ``step`` makes too many bars
    """
    seconds: Counter[int] = Counter()
    without = 0
    ahead: dict[int, int] = {}                                         # how far the clock here is from UTC, looked up for each quarter of an hour
    for t in times:
        if t is None:
            without += 1
            continue
        s = int(t.timestamp() // 1)
        if (off := ahead.get(s // 900)) is None:
            try:
                off = int((t.astimezone().utcoffset() or _dt.timedelta()).total_seconds())
            except (OSError, OverflowError, ValueError):
                off = 0
            ahead[s // 900] = off
        seconds[s + off] += 1
    if not seconds:
        return OverTime([], step, without)
    first, last = min(seconds), max(seconds)

    def slot(s: int, step: int) -> int:                                # 1 January 1970 was a Thursday
        shift = 3 * 86_400 if step % 604_800 == 0 else 0
        return (s + shift) // step

    def many(step: int) -> int:
        return slot(last, step) - slot(first, step) + 1
    if not step:
        step = next((x for x in _STEPS if many(x) <= most), 0)
        while not step or many(step) > most:
            step = step + 4 * 604_800 if step else 4 * 604_800
    if many(step) > _MOST_BARS:
        raise LogError(f"that makes {many(step):,} bars", hint="a longer --step, or a shorter time")
    bars: Counter[int] = Counter()
    for s, n in seconds.items():
        bars[slot(s, step)] += n
    shift = 3 * 86_400 if step % 604_800 == 0 else 0
    return OverTime([(_here(k * step - shift), bars[k]) for k in range(slot(first, step), slot(last, step) + 1)], step, without)


def _here(s: int) -> _dt.datetime:
    t = _EPOCH + _dt.timedelta(seconds=s)
    try:
        return t.astimezone()
    except (OSError, OverflowError, ValueError):
        return t.replace(tzinfo=_dt.timezone.utc)


# ------------------------------------------------------------------ kept by name
@dataclass(frozen=True)
class Search:
    """A search: a ``filter``, and as they're written on the command line, ``since`` and ``until``, fields to count ``by``, whether to show a
    ``chart``, and its ``step``. ``about`` says what it's for."""
    filter: str = ""
    since: str = ""
    until: str = ""
    by: str = ""
    chart: bool = False
    step: str = ""
    about: str = ""


#: The searches that come with it.
SEARCHES: dict[str, Search] = {
    "failed-sign-ins": Search("what = sign-in-failed or what = unknown-user", by="address,user", about="where people couldn't sign in from, and as whom"),
    "sign-ins": Search("what = sign-in", by="user,address", about="who signed in, and from where"),
    "admin": Search("what = admin or what = admin-refused or what = admin-tried", about="each use of administrator rights, or a try at it"),
    "accounts": Search("what = account-added or what = account-removed or what = account-changed or what = account-locked or what = password-changed", about="changes to accounts"),
    "trouble": Search("level >= error", by="host,program", about="what has the most errors"),
    "crashes": Search("what = program-crashed or what = service-failed or what = out-of-memory", about="programs and services that crashed"),
    "installed": Search("what = service-added or what = task-added", about="services and scheduled tasks that were added"),
    "covered-tracks": Search("what = log-cleared or what = time-changed", about="logs that were cleared, and clocks that were changed"),
}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}")


def _kept() -> Store:
    return Store("hearthglyph", kind="log-searches", folder=data_dir("hearthglyph", create=False) / "log-searches")


def saved_searches() -> dict[str, Search]:
    """Every search there is by name: yours, then those that come with it. One of yours takes the place of one of ours with its name."""
    folder = data_dir("hearthglyph", create=False) / "log-searches"
    out: dict[str, Search] = {}
    if folder.is_dir():
        for info in sorted(_kept().list(), key=lambda x: x.name):
            if info.ok and (got := _read(_kept().load(info.name, default=None))) is not None:
                out[info.name] = got
    return out | {k: v for k, v in SEARCHES.items() if k not in out}


def _read(got: Any) -> Search | None:
    if not isinstance(got, dict):
        return None
    return Search(**{k: v for k, v in got.items() if k in Search.__dataclass_fields__ and isinstance(v, bool if k == "chart" else str)})


def find_search(name: str) -> Search:
    """A search by its name.

    :raises LogError: there's none called that
    """
    there = saved_searches()
    if name not in there:
        raise LogError(f"there's no search called {name!r}", hint="there are " + ", ".join(there))
    return there[name]


def save_search(name: str, search: Search) -> None:
    """Keep a search by a name, in place of one of yours that has it.

    :raises LogError: the name can't be used
    :raises QueryError: its filter can't be read
    """
    if not _NAME.fullmatch(name):
        raise LogError(f"{name!r} can't be a search's name", hint="letters, digits, '-', '_' and '.', and no spaces")
    compile_query(search.filter, orders=ORDERS)
    _kept().save(name, asdict(search))


def forget_search(name: str) -> None:
    """Delete one of your searches.

    :raises LogError: there's none of yours called that
    """
    if not _NAME.fullmatch(name) or not (data_dir("hearthglyph", create=False) / "log-searches").is_dir() or not _kept().delete(name):
        raise LogError(f"there's no search of yours called {name!r}", hint="those that come with hearthglyph stay" if name in SEARCHES else None)


def fields_in(text: str, names: "Iterable[str] | None" = COLUMNS) -> list[str]:
    """Field names with commas between them, checked.

    :param names: those there are (None if that isn't known yet)
    :raises LogError: a name is missing, or there's no such field
    """
    out: list[str] = []
    for part in text.split(","):
        if not part.strip():
            raise LogError(f"{text!r} should be names of fields, with a comma between each: address,user")
        try:
            tree = query_tree(json.dumps(part.strip(), ensure_ascii=False) + ' = "x"', list(names) if names is not None else None)
        except QueryError as e:
            raise LogError(e.message.replace("column", "field"), hint=e.hint if (e.hint or "").startswith("did") else None) from None
        if tree[1] not in out:
            out.append(tree[1])
    return out


def narrowed(query: str, values: Iterable[tuple[str, Any]], exclude: bool = False) -> str:
    """A filter that also asks for some values, or with ``exclude``, for anything but them.

    :param values: a field's name and its value, None for what an event doesn't say
    """
    def word(text: str, plain: str) -> str:
        ok = text and all(c.isalnum() or c in plain for c in text) and text.lower() not in ("and", "or", "not")
        return text if ok else '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    parts = []
    for name, v in values:
        said = "-" if v is None else word(v.isoformat(sep=" ") if isinstance(v, _dt.datetime) else str(_plain(v)), "._-/:@")
        parts.append(f"{word(name, '_.@')} {'!=' if exclude else '='} {said}")
    new = f" {'or' if exclude else 'and'} ".join(parts)
    if exclude and len(parts) > 1 and query:
        new = f"({new})"
    query = query.strip()
    if not query or query == new or query.endswith(f" and {new}"):      # it's asked for already
        return new if not query else query
    return f"{query} and {new}" if query_tree(query)[0] != "or" else f"({query}) and {new}"


def counts_csv(names: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    """Counts as CSV, safe to open in a spreadsheet."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow([_spreadsheet_safe(n) for n in names])
    for row in rows:
        w.writerow(["" if v is None else v.isoformat() if isinstance(v, _dt.datetime) else _spreadsheet_safe(v) if isinstance(v, str) else v for v in row])
    return out.getvalue()
