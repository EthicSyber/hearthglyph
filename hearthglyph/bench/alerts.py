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

What's on a list of known bad things (:mod:`hearthglyph.bench.knownbad`) is looked for in the same way. When something new is on a list, the events that were there before are looked through for it
too, in between, the latest first.

What's normal here raises no alert: :meth:`~hearthglyph.bench.logstore.LogStore.add_normal` writes that down, and :func:`normal_choices` has the filters to choose from.
"""
from __future__ import annotations

import datetime as _dt
import json
import time as _time
from typing import Any, Callable, Iterable, Sequence

from .correlate import Burst, Hit
from .detect import Detector
from .knownbad import BadRule, bad_rules
from .logs import Event, _fits
from .logsearch import narrowed
from .logstore import _COLUMNS, _MOST_BEHIND, Alert, LogStore, _text, _ticks
from .sigma import RuleFiles, SigmaCorrelation, SigmaRule

__all__ = ["Watcher", "normal_choices"]

_PLACE = "rules have seen"
_LOOKED_BACK = "known bad looked back"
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
        self._at_least = at_least
        self._lists = list({id(r.bad): r.bad for r in self.detector.rules if isinstance(r, BadRule)}.values())
        self._before: Detector | None = None                           # what came on a list later than the events did
        self._bursts: dict[int, tuple[Burst, int, int]] = {}           # by id(): the alert that each is in, and how many of its events aren't from it
        self._quiet: dict[int, Burst] = {}                             # by id(): those that are normal here, and have been counted
        self._tests: dict[str, Callable[[Event], bool]] = {}           # a filter that says what's normal, ready to use
        self.at = _begin(store)
        self._look_back()
        self._next_back()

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

    def _next_back(self) -> None:
        """See whether there's anything on the lists that the events there are weren't looked through for. How far that's got is kept in the store."""
        got = self.store.noted(_LOOKED_BACK)
        self._back: dict[str, int] = got if isinstance(got, dict) else {"had": 0}
        newest = max((x.newest for x in self._lists), default=0)
        if "at" not in self._back and newest > self._back["had"]:
            self._back = {"had": self._back["had"], "to": newest, "at": self.at + 1}
        self._before = None
        if "at" in self._back and self._lists:                         # without any lists, it waits until there are some
            self._before = Detector(bad_rules(self._lists, self._back["had"], self._back["to"], problems=[]), self._at_least)

    def _step_back(self, most: int, now: float, here: _dt.datetime) -> tuple[list[int], int]:
        """Look through some more of the events that were there before."""
        if self._before is None:
            return [], 0
        some = [*map(self.store._event, self.store._rows(_COLUMNS + ", id", "id < ?", (self._back["at"],), f"ORDER BY id DESC LIMIT {int(most)}"))]
        over = len(some) < most
        back = {"had": self._back["to"]} if over else {**self._back, "at": some[-1].number}
        some.sort(key=lambda e: e.when or here)
        hits = [h for e in some for h in self._before.check(e, now)]
        with self.store._writing():
            new = self._keep(hits, here)
            self.store.note(_LOOKED_BACK, back)
        self._back = back
        if over:
            self._next_back()
        return new, len(some)

    def step(self, most: int = _AT_ONCE, back: bool = True) -> tuple[list[Alert], int]:
        """Try the rules on the next events.

        :param back: when there are none, go on with looking through those that were there before, for what's new on a list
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
        many = len(some)
        if hits:
            with self.store._writing():
                new = self._keep(hits, here)
                self.store.note(_PLACE, at)
        elif at != self.at:
            self.store.note(_PLACE, at)
        self.at = at
        if not some and back:
            more, many = self._step_back(most, now, here)
            new += more
        return (self.store._alerts(f"id IN ({', '.join('?' * len(new))})", new)[::-1] if len(new) <= 900 else [a for n in new for a in self.store._alerts("id = ?", (n,))]) if new else [], many

    def _keep(self, hits: Iterable[Hit], now: _dt.datetime) -> list[int]:
        new = []
        bursts: dict[int, Burst] = {}
        normal: dict[str, list[tuple[int, str]]] = {}
        for number, rule, where in self.store._db.execute("SELECT id, rule, filter FROM normal_here ORDER BY id"):
            normal.setdefault(rule, []).append((number, where))
        for hit in hits:
            if self._is_normal(hit, normal.get(hit.rule.key, ()), now):
                continue
            if isinstance(hit, Burst):                                 # it can come back many times: once is enough
                bursts[id(hit)] = hit
                continue
            number, first = self._put(hit, 1, [hit.event], hit.event.when or now, hit.event.when or now, now)
            if first:
                new.append(number)
        for key, b in bursts.items():
            last = b.event.when or now
            if key in self._bursts:
                _, number, others = self._bursts[key]
                if self._add(number, others + b.count, b.events, b.first, last, now, b.text, _common(b.events)):
                    continue                                           # unless it's been deleted, or put away
            there = self._there(_same(b), last)
            number, first = self._put(b, b.count, b.events, b.first, last, now)
            self._bursts[key] = (b, number, there[1] if there else 0)
            if first:
                new.append(number)
        for some in (self._bursts, self._quiet):
            if len(some) > 1000:                                       # those that are over can't come back
                for k, v in list(some.items()):                        # type: ignore[attr-defined]
                    b = v[0] if isinstance(v, tuple) else v
                    if (b._last or 0) < now.timestamp() - 2 * _long(b.rule):
                        del some[k]                                    # type: ignore[attr-defined]
        return new

    def _is_normal(self, hit: Hit, said: Iterable[tuple[int, str]], now: _dt.datetime) -> bool:
        """Whether what was found is normal here. It's counted there, once for something that goes on."""
        events = hit.events if isinstance(hit, Burst) else [hit.event]
        for number, where in said:
            if where not in self._tests:
                self._tests[where] = _fits(where)
            if all(map(self._tests[where], events)):
                self.store._db.execute("UPDATE normal_here SET times = times + ?, last = max(coalesce(last, 0), ?) WHERE id = ?", (id(hit) not in self._quiet, _ticks(hit.event.when or now), number))
                if isinstance(hit, Burst):
                    self._quiet[id(hit)] = hit
                return True
        self._quiet.pop(id(hit), None)
        return False

    def _there(self, same: str, when: _dt.datetime) -> "tuple[int, int] | None":
        """The alert that something belongs in, and how many events it has."""
        t = _ticks(when)
        return self.store._db.execute("SELECT id, count FROM alerts WHERE same = ? AND normal IS NULL AND last >= ? AND first <= ? ORDER BY last DESC LIMIT 1", (same, t - _A_DAY, t + _A_DAY)).fetchone()

    def _put(self, hit: Hit, count: int, events: Sequence[Event], first: _dt.datetime, last: _dt.datetime, now: _dt.datetime) -> tuple[int, bool]:
        """Put something found in the alert it belongs in, or in a new one. Says which, and whether it's new."""
        same, about = _same(hit), _common(events)
        text, known, value = (hit.text, "", "") if isinstance(hit, Burst) else hit.rule.tells(hit.event)
        there = self._there(same, last)
        if there is not None and self._add(there[0], there[1] + count, events, first, last, now, text, about):
            return there[0], False
        r = hit.rule
        says = {"id": r.id, "author": r.author, "status": r.status, "description": r.description, "condition": r.condition, "for": r.for_log, "false_positives": r.false_positives,
                "references": r.references, "tags": r.tags, "path": r.path, "field": known, "value": value[:1000]}
        number = self.store._db.execute("INSERT INTO alerts (same, rule, title, level, text, host, user, address, count, first, last, made, changed, about) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (
            same, _text(r.key), _text(r.title), r.level, _text(text), *map(_text, about), count, _ticks(first), _ticks(last), _ticks(now), _ticks(now),
            _text(json.dumps({k: v for k, v in says.items() if v})))).lastrowid
        assert number is not None
        self._link(number, events)
        return number, True

    def _add(self, number: int, count: int, events: Sequence[Event], first: _dt.datetime, last: _dt.datetime, now: _dt.datetime, text: str, about: tuple[str, str, str]) -> bool:
        """Add to an alert, unless it isn't there any more, or has become normal."""
        host, user, address = map(_text, about)
        done = self.store._db.execute("UPDATE alerts SET count = ?, first = min(first, ?), last = max(last, ?), changed = ?, text = ?, host = CASE WHEN host = ? THEN host ELSE '' END, "
                                      "user = CASE WHEN user = ? THEN user ELSE '' END, address = CASE WHEN address = ? THEN address ELSE '' END WHERE id = ? AND normal IS NULL",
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
    value = "" if isinstance(hit, Burst) else r.tells(e)[2]            # what's on a list of bad ones
    which: Any = [e.host] if r.seriousness < 2 else [e.host, value] if value else [e.host, e.user, e.address]
    if isinstance(hit, Burst):
        which = [v for _, v in sorted(hit.group.items())]
    return _text(json.dumps([r.key, *(str(x).lower() for x in which)]))


#: What a program, a service or a task is called, by the fields that different logs have for it: the most exact first.
_PROGRAMS = (("Image", "NewProcessName", "exe", "SourceImage", "ProcessName"), ("ServiceName", "TaskName", "unit"))


def normal_choices(alert: Alert, events: Sequence[Event]) -> list[tuple[str, str]]:
    """What could be normal here, going by an alert: each in words, and as the filter for :meth:`~hearthglyph.bench.logstore.LogStore.add_normal`. The first is as
    much like the alert as can be, and the last is everything its rule finds.

    :param events: the events behind the alert
    """
    have: dict[str, tuple[str, str]] = {}                              # what the events have in common: in words, and the field
    for name, words in (("host", "on {}"), ("user", "by {}"), ("address", "from {}")):
        if value := getattr(alert, name):
            have[name] = (words.format(value), name)
    values = {name: getattr(alert, name) for name in have}
    if (known := alert.about.get("field")) and known not in have and known != "message" and all(str(e.more.get(known) or "") == alert.about.get("value") for e in events):
        have["program"], values[known] = (f"with {alert.about['value']}", known), alert.about["value"]         # what's on a list of bad ones
    for names in () if "program" in have else _PROGRAMS:
        for name in names:
            some = {str(e.more.get(name) or "") for e in events}
            if len(some) == 1 and (value := some.pop()):
                have["program"], values[name] = (f"with {value}", name), value
                break
        if "program" in have:
            break
    out: list[tuple[str, str]] = []
    for which in (("host", "user", "address", "program"), ("host", "user", "address"), ("host", "program"), ("program",), ("host", "user"), ("host", "address"), ("user", "address"), ("host",), ("user",), ("address",)):
        if "program" in which and "program" not in have:
            continue
        mine = [have[x] for x in which if x in have]
        # a * in a filter stands for anything, and whoever chose the name may have put one there
        where = narrowed("", [(name, "".join(f"[{c}]" if c in "*?[" else c for c in values[name])) for _, name in mine])
        if mine and where not in [x for _, x in out] and all(map(_fits(where), events)):
            out.append((", ".join(words for words, _ in mine), where))
    return [*out, ("always: this rule raises no alerts any more", "")]
