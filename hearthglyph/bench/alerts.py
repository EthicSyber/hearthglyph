"""Detection rules that watch a store: they're tried on each event as it's added, and what they find is kept beside the events, as alerts.

::

    with LogStore() as store:
        watcher = Watcher(store, load_rules())
        while True:
            new, looked_at = watcher.step()
            for alert in new:
                print(alert.level, alert.rule, alert.host, alert.message)
            if not looked_at:
                time.sleep(1)

:class:`~hearthglyph.bench.collect.Collector` does this when it's given rules. How far the rules have got is written together with the alerts, or neither is, so that
after a restart no alert is missed or there twice.

The same thing again and again is one alert with a count: the same rule, about the same computer, user and address, until it's been quiet for a day. Rules that aren't
serious, ``low`` and ``informational``, have one alert for each computer.
"""
from __future__ import annotations

import datetime as _dt
import json
import time as _time
from typing import Any, Iterable, Sequence

from .correlate import Burst, Hit
from .detect import Detector
from .logs import Event
from .logstore import _MOST_BEHIND, Alert, LogStore, _text, _ticks
from .sigma import RuleFiles, SigmaCorrelation, SigmaRule

__all__ = ["Watcher"]

_PLACE = "rules have seen"
_A_DAY = 86_400 * 10 ** 6
_AT_ONCE = 2000
_BACK = 100_000                                                        # the most events that are gone through again after a restart


def _long(rule: SigmaRule) -> int:
    """How many seconds back what a rule looks at can go."""
    return rule.seconds + max(map(_long, rule.of), default=0) if isinstance(rule, SigmaCorrelation) else 0


def _begin(store: LogStore) -> int:
    """Where the rules have got to in a store. The first time that's here."""
    at = store.noted(_PLACE)
    if not isinstance(at, int):
        at = store.newest
        store.note(_PLACE, at)
    return at


class Watcher:
    """Tries rules on what's added to a store, and keeps what they find there. The first time it begins with what's added from then on, and after that where it left
    off.

    :param store: the store. Only one watcher should be at work on it
    :param rules: the rules
    :param at_least: leave out rules that are less serious than this: one of ``informational low medium high critical``
    """

    def __init__(self, store: LogStore, rules: "RuleFiles | Sequence[SigmaRule]", at_least: str = "") -> None:
        self.store = store
        self.detector = Detector(rules.rules if isinstance(rules, RuleFiles) else rules, at_least)
        self._bursts: dict[int, tuple[Burst, int, int]] = {}           # by id(): the alert that each is in, and how many of its events aren't from it
        self.at = _begin(store)
        self._look_back()

    def _look_back(self) -> None:
        """Go through the last events that were seen again, for the rules over several events: they know what there was then, and which alert it's in."""
        span = max(map(_long, (r for r in self.detector.rules)), default=0)
        if not span:
            return
        now = _time.time()
        last = self.store._one("SELECT max(place) FROM (SELECT place FROM events WHERE id <= ? ORDER BY id DESC LIMIT 1000)", (self.at,))
        if last is None:
            return
        some = self.store._in_order("id <= ? AND place >= ?", (self.at, min(last, int(now * 1e6)) - span * 10 ** 6), _BACK)
        bursts = {id(b): b for e in some for b in self.detector.remind(e, now)}
        for b in bursts.values():
            r = b.rule
            assert isinstance(r, SigmaCorrelation)
            if r.at_the_end:
                continue
            there = self._there(_same(b), b.event.when or b.first)
            if there is not None:
                self._bursts[id(b)] = (b, there[0], there[1] - b.count)

    def step(self, most: int = _AT_ONCE) -> tuple[list[Alert], int]:
        """Try the rules on the next events.

        :returns: the alerts that are new, and how many events there were: 0 if the rules have seen all there are
        """
        now = _time.time()
        here = _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
        some = list(self.store.after(self.at, most))
        if some:
            at = some[-1].number
            some.sort(key=lambda e: e.when or here)                    # they're from several places at once
            hits = [h for e in some for h in self.detector.check(e, now)]
        else:
            at, hits = self.at, [*self.detector.tick(now)]
        new: list[int] = []
        if hits:
            with self.store._writing():
                new = self._keep(hits, here)
                self.store.note(_PLACE, at)
        elif at != self.at:
            self.store.note(_PLACE, at)
        self.at = at
        return (self.store._alerts(f"id IN ({', '.join('?' * len(new))})", new)[::-1] if len(new) <= 900 else [a for n in new for a in self.store._alerts("id = ?", (n,))]) if new else [], len(some)

    def _keep(self, hits: Iterable[Hit], now: _dt.datetime) -> list[int]:
        new = []
        bursts: dict[int, tuple[Burst, list[Event]]] = {}
        for hit in hits:
            if isinstance(hit, Burst):                                 # it can come back many times: once is enough
                bursts.setdefault(id(hit), (hit, []))[1].append(hit.event)
                continue
            number, first = self._put(hit, 1, [hit.event], hit.event.when or now, hit.event.when or now, now)
            if first:
                new.append(number)
        for key, (b, events) in bursts.items():
            last = b.event.when or now
            if key in self._bursts:
                _, number, others = self._bursts[key]
                if self._add(number, others + b.count, events, b.first, last, now, b.text, _common(b.events)):
                    continue                                           # unless it's been deleted
            there = self._there(_same(b), last)
            number, first = self._put(b, b.count, b.events, b.first, last, now)
            self._bursts[key] = (b, number, there[1] if there else 0)
            if first:
                new.append(number)
        if len(self._bursts) > 1000:                                   # those that are over can't come back
            self._bursts = {k: v for k, v in self._bursts.items() if (v[0]._last or 0) >= now.timestamp() - 2 * _long(v[0].rule)}
        return new

    def _there(self, same: str, when: _dt.datetime) -> "tuple[int, int] | None":
        """The alert that something belongs in, and how many events it has."""
        t = _ticks(when)
        return self.store._db.execute("SELECT id, count FROM alerts WHERE same = ? AND last >= ? AND first <= ? ORDER BY last DESC LIMIT 1", (same, t - _A_DAY, t + _A_DAY)).fetchone()

    def _put(self, hit: Hit, count: int, events: Sequence[Event], first: _dt.datetime, last: _dt.datetime, now: _dt.datetime) -> tuple[int, bool]:
        """Put something found in the alert it belongs in, or in a new one. Says which, and whether it's new."""
        same, about = _same(hit), _common(events)
        text = hit.text if isinstance(hit, Burst) else ""
        there = self._there(same, last)
        if there is not None and self._add(there[0], there[1] + count, events, first, last, now, text, about):
            return there[0], False
        r = hit.rule
        says = {"id": r.id, "author": r.author, "status": r.status, "description": r.description, "condition": r.condition, "for": r.for_log, "false_positives": r.false_positives,
                "references": r.references, "tags": r.tags, "path": r.path}
        number = self.store._db.execute("INSERT INTO alerts (same, rule, title, level, text, host, user, address, count, first, last, made, changed, about) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            same, _text(r.key), _text(r.title), r.level, _text(text), *map(_text, about), count, _ticks(first), _ticks(last), _ticks(now), _ticks(now),
            _text(json.dumps({k: v for k, v in says.items() if v})))).lastrowid
        assert number is not None
        self._link(number, events)
        return number, True

    def _add(self, number: int, count: int, events: Sequence[Event], first: _dt.datetime, last: _dt.datetime, now: _dt.datetime, text: str, about: tuple[str, str, str]) -> bool:
        """Add to an alert, unless it isn't there any more."""
        host, user, address = map(_text, about)
        done = self.store._db.execute("UPDATE alerts SET count = ?, first = min(first, ?), last = max(last, ?), changed = ?, text = ?, host = CASE WHEN host = ? THEN host ELSE '' END, "
                                      "user = CASE WHEN user = ? THEN user ELSE '' END, address = CASE WHEN address = ? THEN address ELSE '' END WHERE id = ?",
                                      (count, _ticks(first), _ticks(last), _ticks(now), _text(text), host, user, address, number)).rowcount
        if done:
            self._link(number, events)
        return bool(done)

    def _link(self, number: int, events: Iterable[Event]) -> None:
        db = self.store._db
        db.executemany("INSERT OR IGNORE INTO alert_events VALUES (?, ?)", [(number, e.number) for e in events if e.number])
        if self.store._one("SELECT count(*) FROM alert_events WHERE alert = ?", (number,)) > _MOST_BEHIND:
            db.execute("DELETE FROM alert_events WHERE alert = ? AND event NOT IN (SELECT event FROM alert_events WHERE alert = ? ORDER BY event DESC LIMIT ?)", (number, number, _MOST_BEHIND))


def _common(events: Sequence[Event]) -> tuple[str, str, str]:
    """The computer, the user and the address, each if it's the same in all of them."""
    host, user, address = (next(iter(some)) if len(some := {getattr(e, k) for e in events}) == 1 else "" for k in ("host", "user", "address"))
    return host, user, address


def _same(hit: Hit) -> str:
    """What makes something found the same as something before."""
    r, e = hit.rule, hit.event
    which: Any = [e.host] if r.seriousness < 2 else [e.host, e.user, e.address]
    if isinstance(hit, Burst):
        which = [v for _, v in sorted(hit.group.items())]
    return _text(json.dumps([r.key, *(str(x).lower() for x in which)]))
