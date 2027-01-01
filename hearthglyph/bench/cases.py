"""Cases: what belongs together, gathered in one place. Alerts, events of any kind and your own notes, until you know what it was.

::

    with LogStore() as store:
        cases = Cases(store)
        case = cases.new("Who is trying ana's password?", alerts=store.alerts(at_least="high"))
        cases.note(case.number, "Asked Ana. She wasn't at work that day.")
        cases.close(case.number, "Changed the password. Nobody got in.")
        save_case(cases.get(case.number), "ana.html")

Cases are in the store, and what's put in one is copied there. So it's still there when the store drops its oldest events to make room. Only deleting the events yourself
(:meth:`~hearthglyph.bench.logstore.LogStore.remove`) deletes them from cases too.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from .logs import COLUMNS, Event, one_line
from .logstore import _EPOCH, Alert, LogStore, StoreError, _moment, _text, _ticks

__all__ = ["Cases", "Case", "CaseThing", "save_case", "case_html", "case_markdown"]


@dataclass
class CaseThing:
    """Something in a case. ``kind`` is ``alert``, ``event`` or ``note``: an ``alert`` comes with the ``events`` behind it, an event is the only one in ``events``, and a note is ``text``.
    ``added`` is when it was put there, and ``number`` its number in the case."""
    number: int
    kind: str
    added: _dt.datetime
    alert: "Alert | None" = None
    events: list[Event] = field(default_factory=list)
    text: str = ""

    @property
    def when(self) -> _dt.datetime:
        """When it happened. For a note, that's when it was written."""
        return self.alert.last if self.alert is not None else self.events[0].when or self.added if self.kind == "event" and self.events else self.added

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        out: dict[str, Any] = {"kind": self.kind, "added": self.added.isoformat()}
        if self.alert is not None:
            out["alert"] = self.alert.to_dict()
        if self.events:
            out["events"] = [e.to_dict() for e in self.events]
        if self.text:
            out["text"] = self.text
        return out


@dataclass
class Case:
    """A case. ``closed`` is when it was closed, or None, and ``outcome`` what came of it then. ``things`` is what's in it, in the order it happened (empty in a list of cases, which only has
    how many there are of each ``kind``, in ``counts``)."""
    number: int
    title: str
    made: _dt.datetime
    changed: _dt.datetime
    closed: "_dt.datetime | None" = None
    outcome: str = ""
    things: list[CaseThing] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def events(self) -> list[Event]:
        """All its events, those behind its alerts too, each once, in order of time."""
        got: dict[Any, Event] = {}
        for t in self.things:
            for e in t.events:
                got.setdefault(e.number or id(e), e)
        return sorted(got.values(), key=lambda e: (e.when or _EPOCH, e.number))

    def about(self, name: str) -> list[str]:
        """What its events and alerts have for ``host``, ``user`` or ``address``, each once, the most frequent first."""
        got: dict[str, int] = {}
        for x in (*self.events, *(t.alert for t in self.things if t.alert is not None)):
            if value := getattr(x, name):
                got[value] = got.get(value, 0) + 1
        return sorted(got, key=lambda v: (-got[v], v))

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON."""
        return {"number": self.number, "title": self.title, "made": self.made.isoformat(), "changed": self.changed.isoformat(), "closed": self.closed.isoformat() if self.closed else None,
                "outcome": self.outcome, **({"things": [t.to_dict() for t in self.things]} if self.things else {"counts": self.counts})}


def _packed(e: Event) -> list[Any]:
    return [_ticks(e.when) if e.when is not None else None, *(getattr(e, c) for c in COLUMNS[1:]), e.more, e.raw, e.number]


def _event(x: Sequence[Any]) -> Event:
    when, *rest, more, raw, number = x
    return Event(_moment(when), **dict(zip(COLUMNS[1:], rest)), more=more, raw=raw, number=number)


def _packed_alert(a: Alert, events: Iterable[Event]) -> str:
    return _text(json.dumps({"alert": {**a.__dict__, **{k: _ticks(getattr(a, k)) for k in ("first", "last", "made", "changed")}}, "events": [_packed(e) for e in events]}))


class Cases:
    """The cases in a store.

    :param store: the store, opened
    """

    def __init__(self, store: LogStore) -> None:
        self.store = store

    def _rows(self, sql: str, values: Sequence[Any] = ()) -> list[Any]:
        try:
            return self.store._db.execute(sql, values).fetchall()
        except self.store._error as e:
            raise self.store._failed(e) from None

    def all(self) -> list[Case]:
        """Every case, without what's in it: those that are open first, and the last that something was done with before the others."""
        counts: dict[int, dict[str, int]] = {}
        for number, kind, n in self._rows("SELECT case_id, kind, count(*) FROM case_things GROUP BY case_id, kind"):
            counts.setdefault(number, {})[kind] = n
        return [Case(n, title, _moment(made) or _EPOCH, _moment(changed) or _EPOCH, _moment(closed), outcome, [], counts.get(n, {}))
                for n, title, made, changed, closed, outcome in self._rows("SELECT id, title, made, changed, closed, outcome FROM cases ORDER BY closed IS NOT NULL, changed DESC, id DESC")]

    def get(self, number: int) -> Case:
        """A case with what's in it. An alert that something was added to since it was put there is brought up to date.

        :raises StoreError: there's none with that number
        """
        case = next((c for c in self.all() if c.number == number), None)
        if case is None:
            raise StoreError(f"there's no case {number}", hint="hearthglyph detect --cases lists them")
        for n, kind, added, of, said in self._rows("SELECT id, kind, added, number, said FROM case_things WHERE case_id = ? ORDER BY id", (number,)):
            thing = CaseThing(n, kind, _moment(added) or _EPOCH)
            if kind == "note":
                thing.text = said
            elif kind == "event":
                thing.events = [_event(json.loads(said))]
            else:
                got = json.loads(said)
                thing.events = [_event(x) for x in got["events"]]
                thing.alert = Alert(**{**got["alert"], **{k: _moment(got["alert"][k]) or _EPOCH for k in ("first", "last", "made", "changed")}})
                now = self.store._alerts("id = ?", (of,))
                if now and case.closed is None and (now[0].changed, now[0].done, now[0].normal) != (thing.alert.changed, thing.alert.done, thing.alert.normal):
                    thing.alert, events = now[0], self.store.alert_events(of)
                    have = {e.number for e in events}
                    thing.events = sorted([*(e for e in thing.events if e.number not in have), *events], key=lambda e: (e.when or _EPOCH, e.number))
                    with self.store._writing():
                        self.store._db.execute("UPDATE case_things SET said = ? WHERE id = ?", (_packed_alert(thing.alert, thing.events), n))
            case.things.append(thing)
        case.things.sort(key=lambda t: t.when)
        return case

    def of(self, alert: Alert) -> list[int]:
        """The numbers of the cases an alert is in."""
        return [n for (n,) in self._rows("SELECT case_id FROM case_things WHERE kind = 'alert' AND number = ? ORDER BY case_id", (alert.number,))]

    def _touch(self, number: int) -> int:
        now = _ticks(_dt.datetime.now(_dt.timezone.utc))
        if not self.store._db.execute("UPDATE cases SET changed = ? WHERE id = ?", (now, number)).rowcount:
            raise StoreError(f"there's no case {number}", hint="hearthglyph detect --cases lists them")
        return now

    def new(self, title: str, alerts: Iterable[Alert] = (), events: Iterable[Event] = ()) -> Case:
        """Begin a case."""
        title = one_line(" ".join(title.split()), 200)
        if not title:
            raise StoreError("a case needs a title")
        now = _ticks(_dt.datetime.now(_dt.timezone.utc))
        with self.store._writing():
            number = self.store._db.execute("INSERT INTO cases (title, made, changed, outcome) VALUES (?, ?, ?, '')", (_text(title), now, now)).lastrowid
            assert number is not None
            self._put(number, now, alerts, events)
        return self.get(number)

    def _put(self, number: int, now: int, alerts: Iterable[Alert], events: Iterable[Event]) -> int:
        new = 0
        for kind, x in [*(("alert", a) for a in alerts), *(("event", e) for e in events)]:
            if x.number and self.store._one("SELECT count(*) FROM case_things WHERE case_id = ? AND kind = ? AND number = ?", (number, kind, x.number)):
                continue
            said = _packed_alert(x, self.store.alert_events(x.number)) if isinstance(x, Alert) else _text(json.dumps(_packed(x), default=str))
            self.store._db.execute("INSERT INTO case_things (case_id, kind, number, added, said) VALUES (?, ?, ?, ?, ?)", (number, kind, x.number, now, said))
            new += 1
        return new

    def add(self, number: int, alerts: Iterable[Alert] = (), events: Iterable[Event] = ()) -> int:
        """Put alerts and events in a case. What's in it already isn't put there again.

        :returns: how many weren't in it
        """
        with self.store._writing():
            return self._put(number, self._touch(number), alerts, events)

    def note(self, number: int, text: str) -> None:
        """Write a note in a case."""
        text = text.strip()
        if not text:
            raise StoreError("there's nothing in the note")
        with self.store._writing():
            self.store._db.execute("INSERT INTO case_things (case_id, kind, number, added, said) VALUES (?, 'note', 0, ?, ?)", (number, self._touch(number), _text(text)))

    def take_out(self, number: int, thing: int) -> None:
        """Take something out of a case, by its :class:`CaseThing`'s number."""
        with self.store._writing():
            self._touch(number)
            self.store._db.execute("DELETE FROM case_things WHERE case_id = ? AND id = ?", (number, thing))

    def rename(self, number: int, title: str) -> None:
        """Give a case another title."""
        title = one_line(" ".join(title.split()), 200)
        if not title:
            raise StoreError("a case needs a title")
        with self.store._writing():
            self._touch(number)
            self.store._db.execute("UPDATE cases SET title = ? WHERE id = ?", (_text(title), number))

    def close(self, number: int, outcome: str = "") -> None:
        """Close a case, with what came of it. Its alerts are marked as looked at, and aren't brought up to date in it any more."""
        self.get(number)                                               # its alerts as they are now
        with self.store._writing():
            now = self._touch(number)
            self.store._db.execute("UPDATE cases SET closed = ?, outcome = ? WHERE id = ?", (now, _text(outcome.strip()), number))
            self.store._db.execute("UPDATE alerts SET done = changed WHERE id IN (SELECT number FROM case_things WHERE case_id = ? AND kind = 'alert')", (number,))

    def reopen(self, number: int) -> None:
        """Open a case that was closed again."""
        with self.store._writing():
            self._touch(number)
            self.store._db.execute("UPDATE cases SET closed = NULL, outcome = '' WHERE id = ?", (number,))

    def delete(self, number: int) -> None:
        """Delete a case, and the copies in it. The alerts and events in the store stay."""
        with self.store._writing():
            self._touch(number)
            self.store._db.execute("DELETE FROM case_things WHERE case_id = ?", (number,))
            self.store._db.execute("DELETE FROM cases WHERE id = ?", (number,))


# ------------------------------------------------------------ reports
def _time(when: "_dt.datetime | None", seconds: bool = True) -> str:
    return f"{when.astimezone():%Y-%m-%d %H:%M{':%S' if seconds else ''}}" if when is not None else ""


def _facts(case: Case) -> list[tuple[str, str]]:
    """What there is to say about a case before what's in it."""
    events = [e.when for e in case.events if e.when is not None]
    out = [("Begun", _time(case.made, False)), ("Closed" if case.closed else "Still open", f"{_time(case.closed, False)}" if case.closed else f"last worked on {_time(case.changed, False)}")]
    if case.outcome:
        out.append(("What came of it", case.outcome))
    if events:
        out.append(("What happened", f"{len(case.events):,} event{'s' * (len(case.events) != 1)}, from {_time(min(events))} to {_time(max(events))}"))
    for name, words in (("host", "Computers"), ("user", "Accounts"), ("address", "Addresses")):
        if some := case.about(name):
            out.append((words, ", ".join(some[:30]) + (f" and {len(some) - 30:,} more" if len(some) > 30 else "")))
    return out


def _parts(case: Case) -> tuple[list[CaseThing], list[CaseThing], str]:
    zone = f"{_dt.datetime.now().astimezone():%z}"
    return [t for t in case.things if t.kind == "note"], [t for t in case.things if t.alert is not None], f"Times are {zone[:3]}:{zone[3:]} from UTC."


def case_html(case: Case) -> str:
    """A case as a web page of its own, to read, keep or print. It has no scripts and fetches nothing."""
    from .scanfile import _STYLE, _e, _list
    notes, alerts, zone = _parts(case)
    colour = {"critical": "bad", "high": "bad", "medium": "warn"}
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
           f"<title>{_e(case.title)}</title><style>{_STYLE}</style></head><body>", f"<h1>{_e(case.title)}</h1><p class=soft>Case {case.number}. {_e(zone)}</p>",
           "<div class=wide><table>" + "".join(f"<tr><th>{_e(k)}<td>{_e(v)}</tr>" for k, v in _facts(case)) + "</table></div>"]
    if notes:
        out.append("<h2>Notes</h2>" + _list(f"<span class=soft>{_e(_time(t.added, False))}</span> " + _e(t.text).replace("\n", "<br>") for t in notes))
    if alerts:
        out.append("<h2>Alerts</h2>")
    for t in alerts:
        a = t.alert
        assert a is not None
        out.append(f"<section class=device><h3>{_e(a.rule)}</h3><p><strong class={colour.get(a.level, 'soft')}>{_e(a.level)}</strong> <span class=soft>{a.count:,} event{'s' * (a.count != 1)}, "
                   f"{_e(_time(a.first))} to {_e(_time(a.last))}{''.join(f' · {_e(x)}' for x in (a.host, a.user, a.address) if x)}</span></p>"
                   + "".join(f"<p>{_e(x)}</p>" for x in (a.text, a.about.get("description", "")) if x) + f"<p class=soft>Rule by {_e(a.about.get('author') or 'nobody named')}</p></section>")
    if case.events:
        rows = "".join(f"<tr><td class=n>{_e(_time(e.when))}<td class=n>{_e(e.host)}<td>{_e(one_line(e.message, 2000))}</tr>" for e in case.events)
        out.append(f"<h2>What happened, in order</h2><div class=wide><table><tr><th>Time<th>Computer<th>Event</tr>{rows}</table></div>")
    out.append("<div class=box><p class=soft>This page has names, addresses and what people did: think about who you give it to.</p></div><p class=soft>Made by hearthglyph detect.</p></body></html>")
    return "\n".join(out) + "\n"


def case_markdown(case: Case) -> str:
    """A case as Markdown, to paste where that's read."""
    def plain(text: Any) -> str:
        return re.sub(r"([\\`*_{}\[\]<>|#~!&])", r"\\\1", one_line(str(text), 2000))
    notes, alerts, zone = _parts(case)
    out = [f"# {plain(case.title)}", "", f"Case {case.number}. {zone}", "", *(f"- {k}: {plain(v)}" for k, v in _facts(case))]
    if notes:
        out += ["", "## Notes", ""] + [f"- {_time(t.added, False)}: " + "  \n  ".join(plain(x) for x in t.text.split("\n")) for t in notes]
    if alerts:
        out += ["", "## Alerts", ""]
        for t in alerts:
            a = t.alert
            assert a is not None
            out.append(f"- **{plain(a.rule)}** ({a.level}): {a.count:,} event{'s' * (a.count != 1)}, {_time(a.first)} to {_time(a.last)}" + "".join(f", {plain(x)}" for x in (a.host, a.user, a.address) if x)
                       + (f". {plain(a.text)}" if a.text else "") + f". Rule by {plain(a.about.get('author') or 'nobody named')}")
    if case.events:
        out += ["", "## What happened, in order", "", "| Time | Computer | Event |", "|---|---|---|"] + [f"| {_time(e.when)} | {plain(e.host)} | {plain(e.message)} |" for e in case.events]
    return "\n".join(out) + "\n"


def save_case(case: Case, path: "str | Path") -> Path:
    """Save a case as a report, by the name's ending: ``.html`` to read or print, ``.md`` for Markdown, or ``.json`` with everything in it. Only your account can read the file.

    :raises StoreError: it ends in something else
    :raises StorageError: it can't be written
    """
    from ..term.store import atomic_write
    path = Path(path).expanduser()
    kind = path.suffix.lower()
    if kind not in (".html", ".htm", ".md", ".json"):
        raise StoreError(f"{path.name or 'the file'} should end in .html, .md or .json")
    text = json.dumps(case.to_dict(), indent=2, default=str) + "\n" if kind == ".json" else case_markdown(case) if kind == ".md" else case_html(case)
    out = atomic_write(path, text)
    try:
        out.chmod(0o600)
    except OSError:
        pass
    return out
