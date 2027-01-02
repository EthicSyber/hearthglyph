"""Rules over several events, tried as the events go by: so many in so long, many different values, one thing and then another.

::

    for hit in detector.check(event):                       # hearthglyph.bench.detect.Detector
        if isinstance(hit, Burst):
            print(hit.rule.title, hit.text)                 # 14 events in 3 min 5 s, with the same address: 203.0.113.9
            for e in hit.events:
                print("  ", e.when, e.message)

The time slides: ten within ten minutes are found whenever the ten minutes began. Only what could still matter is kept, so a log can be as long as it likes. What
goes on after a rule has found something adds to the same find, for as long as the rule goes on fitting within its time, and isn't found again each time.

Some can only be told once the time is over, as "fewer than 5" is true of every beginning. Their time begins with the first event, and the next time with the first
after that.
"""
from __future__ import annotations

import datetime as _dt
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from .logs import Event
from .sigma import Reason, SigmaCorrelation, SigmaRule, _Look, _span, _text

__all__ = ["Hit", "Burst", "Correlator"]

_BEHIND = 200                                                          # events kept of each find
_GROUPS = 20_000                                                       # groups that one rule looks at together
_VALUES = 1000                                                         # different values that are told apart for show
_SUMS = 100_000                                                        # values added up at a time
_COMPUTER = ("computer", "computername", "hostname", "host")


@dataclass
class Hit:
    """A rule and an event it fits."""
    rule: SigmaRule
    event: Event
    again: bool = field(default=False, kw_only=True)                   # it was there already, and has come back with more events

    @property
    def why(self) -> list[Reason]:
        """What in the event the rule was looking for."""
        return self.rule.why(self.event)

    @property
    def text(self) -> str:
        """In a line, if its rule has anything to say beyond its name."""
        return self.rule.tells(self.event)[0]


@dataclass
class Burst(Hit):
    """Events that are what a rule over several is looking for, together: ``event`` is the latest of them. ``count`` is how many there were, and ``group`` what was the same in all
    of them, by the field. ``amount`` is what the rule counted, if that's not the events: different values, or what they come to."""
    first: _dt.datetime = field(default_factory=lambda: _dt.datetime.now(_dt.timezone.utc))
    count: int = 1
    group: dict[str, str] = field(default_factory=dict)
    amount: float | None = None
    _behind: "deque[tuple[Event, SigmaRule]]" = field(default_factory=lambda: deque(maxlen=_BEHIND), repr=False)
    _values: dict[Any, str] = field(default_factory=dict, repr=False)
    _last: float = field(default=0.0, repr=False)                      # when the rule last fitted

    @property
    def events(self) -> list[Event]:
        """The events, in order of time: the latest 200 if there were more."""
        return [e for e, _ in self._behind]

    def why_of(self, event: Event) -> list[Reason]:
        """What in one of the events made it count."""
        return next((r.why(event) for e, r in self._behind if e is event), [])

    @property
    def why(self) -> list[Reason]:
        """What in the latest event made it count."""
        return self.why_of(self.event)

    @property
    def text(self) -> str:
        """In a line: what was counted, in how long, and what was the same."""
        r = self.rule
        assert isinstance(r, SigmaCorrelation)
        last = self.event.when or self.first
        time = " in " + _span(max(0.0, (last - self.first).total_seconds()))
        events = f"{self.count:,} event{'s' * (self.count != 1)}"
        if r.kind == "value_count":
            some = list(self._values.values())
            many = f"{len(some):,}{' or more' * (len(some) >= _VALUES)}"
            out = f"{many} different values of {' and '.join(r.counted)}{time}: {', '.join(some[:5])}" + (f" and {len(some) - 5:,} more" if len(some) > 5 else "")
        elif r.kind in ("value_sum", "value_avg"):
            out = f"{r.counted[0]} {'comes to' if r.kind == 'value_sum' else 'is, on average,'} {self.amount:,.10g}, over {events}{time}"
        elif r.kind == "event_count":
            out = events + time
        else:
            out = ("one after the other" if r.kind == "temporal_ordered" else "together") + f", {events}{time}"
        same = ", ".join(f"{k}: {v or 'this computer'}" for k, v in self.group.items())
        return out + (f", with the same {same}" if same else "")


_Item = tuple[float, Event, SigmaRule, "Burst | None"]                 # when, the event, the rule it fitted, and what it completed if that's over several events


class _Group:
    """What's known about the events that have the same values, for one rule."""
    __slots__ = ("names", "latest", "start", "count", "times", "values", "numbers", "total", "steps", "behind", "burst")

    def __init__(self, names: dict[str, str], keep: int, when: float) -> None:
        self.names = names
        self.latest = self.start = when
        self.count = 0
        self.times: deque[float] = deque()                             # of events, no more than are needed
        self.values: dict[Any, tuple[float, str, _Item]] = {}          # the last of each value, or of each rule, the longest ago first
        self.numbers: deque[tuple[float, float]] = deque()
        self.total = 0.0                                               # what the numbers come to
        self.steps: dict[tuple[int, int], tuple[float, tuple[_Item, ...]]] = {}        # by the rule and how many steps came to it: when the latest began, and its events
        self.behind: deque[_Item] = deque(maxlen=max(1, min(keep, _BEHIND)))
        self.burst: Burst | None = None


def _number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


class _Watch:
    """One rule over several events, with what's going on in each group."""

    def __init__(self, rule: SigmaCorrelation) -> None:
        self.rule = rule
        self.groups: dict[tuple[str, ...], _Group] = {}                # the one that was quiet longest first
        self.ending: deque[tuple[float, tuple[str, ...], _Group]] = deque()       # when the time of each is over, if that matters
        self.tally: dict[int, list[int]] = {}                          # for each of its rules (-1: for what's counted), events that could be placed and that couldn't
        self.missing: dict[int, str] = {}                              # and what those didn't say
        self.crowded = False
        self.ends = rule.at_the_end
        self.need = 0 if self.ends or rule.kind == "value_sum" else rule.least
        self.most = max((n for _, n in rule.how_many), default=0) + 2  # when it's told at the end, counting further than this changes nothing

    # ------------------------------------------------------------ which group
    def _told(self, index: int, item: _Item, look: "_Look", names: Sequence[str]) -> list[str] | None:
        """The values that an event has for some fields, or None if it doesn't have them all."""
        _, event, rule, burst = item
        out = []
        for name in names:
            got = next((v for k, v in burst.group.items() if k.lower() == name.lower()), None) if burst is not None else None
            if got is None:
                assert rule._source is not None
                some = look.values(rule._source, name)
                got = _text(some[0]) if some else ""
                if not got and (index < 0 or name.lower() not in _COMPUTER):          # this computer's own log often leaves its name out
                    self.missing[index] = name
                    return None
            out.append(got)
        return out

    def _counted(self, item: _Item, look: "_Look") -> list[str] | None:
        """The values that are counted."""
        got = self._told(-1, item, look, self.rule.counted)
        self.tally.setdefault(-1, [0, 0])[got is None] += 1
        return got

    def _groups_of(self, index: int, item: _Item, look: "_Look") -> dict[tuple[str, ...], list[str]]:
        when, _, _, burst = item
        names = self.rule._named[index]
        some = [(item, look)]
        if burst is not None and not burst.again:                      # whatever its events have: each name that was tried, when several were
            some = [((when, e, r, burst), _Look(e)) for e, r in burst._behind]
        out: dict[tuple[str, ...], list[str]] = {}
        for x, its_look in some:
            told = self._told(index, x, its_look, names)
            if told is not None:
                out.setdefault(tuple(v.lower() for v in told), told)
        return out

    # ----------------------------------------------------------------- events
    def add(self, some: list[tuple[int, _Item]], look: "_Look") -> list[Burst]:
        """Count an event, which one or several of its rules fitted."""
        by: dict[tuple[str, ...], tuple[list[str], list[tuple[int, _Item]]]] = {}
        for index, item in some:
            if item[3] is not None and item[3].again and not self.rule.kind.startswith("temporal"):
                continue                                               # it counts once, however long it goes on
            there = self._groups_of(index, item, look)
            for key, told in there.items():
                by.setdefault(key, (told, []))[1].append((index, item))
            self.tally.setdefault(index, [0, 0])[not there] += 1
        out: list[Burst] = []
        for key, (told, items) in by.items():
            when = items[0][1][0]
            g = self.groups.pop(key, None)
            if g is not None and when < g.latest - self.rule.seconds:  # the clock went back, or it's from another file: begin again
                out += self._over(g)
                g = None
            if g is not None and self.ends and when > g.start + self.rule.seconds:
                out += self._over(g)
                g = None
            if g is None:
                g = _Group(dict(zip(self.rule.group_by, told)), _BEHIND if not self.need else max(self.need, 50) if self.rule.kind == "value_count" else self.need, when)
                if self.ends:
                    self.ending.append((when + self.rule.seconds, key, g))
            self.groups[key] = g
            g.latest, g.start = max(g.latest, when), min(g.start, when)
            got = self._note(g, items, look) if self.ends else self._slide(g, items, look)
            if got is not None:
                out.append(got)
        if by:
            out += self.quiet(max(g.latest for g in [self.groups[k] for k in by]))
        while len(self.groups) > _GROUPS:
            self.crowded = True
            out += self._over(self.groups.pop(next(iter(self.groups))))
        return out

    def quiet(self, now: float) -> list[Burst]:
        """Let go of groups that are too long ago to matter."""
        out: list[Burst] = []
        if self.ends:
            while self.ending and self.ending[0][0] < now:
                _, key, g = self.ending.popleft()
                if self.groups.get(key) is g:
                    out += self._over(self.groups.pop(key))
            return out
        while self.groups:
            key = next(iter(self.groups))
            if self.groups[key].latest >= now - self.rule.seconds:
                break
            del self.groups[key]
        return out

    def finish(self) -> list[Burst]:
        """There are no more events."""
        out = [x for g in self.groups.values() for x in self._over(g)]
        self.groups.clear()
        return out

    # ------------------------------------------------- what's told as it goes
    def _slide(self, g: _Group, items: list[tuple[int, _Item]], look: "_Look") -> Burst | None:
        rule, since = self.rule, g.latest - self.rule.seconds
        kind, item = rule.kind, items[0][1]
        when, value, shown = item[0], None, ""
        behind: Iterable[_Item] = ()
        if kind == "event_count":
            _put(g.times, when, self.need)
            g.behind.append(item)
            fits = len(g.times) >= self.need and g.times[0] >= since
            behind = g.behind
        elif kind == "value_count":
            told = self._counted(item, look)
            if told is None:
                return None
            value, shown = tuple(x.lower() for x in told), " ".join(told)
            _put_value(g.values, value, (when, shown, item), self.need)
            fits = len(g.values) >= self.need and next(iter(g.values.values()))[0] >= since
            g.behind.append(item)
            behind = [x for x in g.behind if x[0] >= since] + [x[2] for x in g.values.values()] if fits else ()
        elif kind == "value_sum":
            n = _number((self._counted(item, look) or [None])[0])
            if n is None:
                return None
            _put_number(g.numbers, when, n)
            g.behind.append(item)
            g.total += n
            while g.numbers and (g.numbers[0][0] < since or len(g.numbers) > _SUMS):
                g.total -= g.numbers.popleft()[1]
            while g.behind and g.behind[0][0] < since:
                g.behind.popleft()
            if len(g.numbers) < 100 or not g.count % 1000:             # adding and taking away leaves a little behind each time
                g.total = math.fsum(x for _, x in g.numbers)
            fits = rule.enough(g.total)
            behind = g.behind
        elif kind == "temporal":
            for index, x in items:
                _put_value(g.values, index, (x[0], "", x), len(rule.of))
            fits = sum(t >= since for t, _, _ in g.values.values()) >= self.need
            behind = [x for t, _, x in g.values.values() if t >= since]
        else:
            done = self._step(g, items, since)
            fits, behind = done is not None, done or ()
        b = g.burst
        if b is not None and g.latest - b._last > rule.seconds:
            b = g.burst = None
        if kind in ("event_count", "value_count", "value_sum"):
            g.count += 1
            if b is None and not fits:
                return None
        elif not fits:
            return None
        if b is None:
            b = g.burst = self._burst(g, behind, item[1])
            if kind == "value_count":
                b._values = {k: v[1] for k, v in g.values.items()}
        else:
            b.again = True
            for _, x in items[:1]:
                _add(b, x)
        if kind == "value_count" and (len(b._values) < _VALUES):
            b._values.setdefault(value, shown)
        if kind == "value_count":
            b.amount = len(b._values)
        elif kind == "value_sum":
            b.amount = g.total
        if fits:
            b._last = g.latest
        return b

    def _step(self, g: _Group, items: list[tuple[int, _Item]], since: float) -> "tuple[_Item, ...] | None":
        """One thing after another: for each rule and each number of steps that end in it, the latest beginning is all that matters."""
        new: dict[tuple[int, int], tuple[float, tuple[_Item, ...]]] = {}
        for index, item in items:
            new[index, 1] = (item[0], (item,))
            for (i, n), (start, chain) in g.steps.items():
                if i < index and start >= since and item[0] >= chain[-1][0] and ((index, n + 1) not in new or start > new[index, n + 1][0]):
                    new[index, n + 1] = (start, (*chain, item))
        for k, v in new.items():
            if k not in g.steps or v[0] >= g.steps[k][0]:
                g.steps[k] = v
        return max((v[1] for k, v in new.items() if k[1] >= self.need), key=len, default=None)

    # ---------------------------------------------- what's told when it's over
    def _note(self, g: _Group, items: list[tuple[int, _Item]], look: "_Look") -> Burst | None:
        rule, item = self.rule, items[0][1]
        if rule.kind != "event_count":
            told = self._counted(item, look)
            if told is None:
                return None
            if rule.kind == "value_count":
                if len(g.values) < self.most:
                    g.values.setdefault(tuple(x.lower() for x in told), (item[0], " ".join(told), item))
            elif (n := _number(told[0])) is None:
                return None
            else:
                g.total += n
        g.count += 1
        g.behind.append(item)
        return None

    def _over(self, g: _Group) -> list[Burst]:
        """The time is over for a group: say what came of it, if that's only told at the end."""
        rule = self.rule
        if not self.ends or not g.count:
            return []
        amount = {"event_count": g.count, "value_count": len(g.values), "value_sum": g.total, "value_avg": g.total / g.count}[rule.kind]
        if not rule.enough(amount):
            return []
        b = self._burst(g, g.behind, g.behind[-1][1])
        b.count, b.amount = g.count, None if rule.kind == "event_count" else amount
        b.first = _dt.datetime.fromtimestamp(g.start, b.event.when.tzinfo if b.event.when else None)
        b._values = {k: v[1] for k, v in g.values.items()}
        return [b]

    def _burst(self, g: _Group, behind: Iterable[_Item], event: Event) -> Burst:
        b = Burst(self.rule, event, group=dict(g.names), count=0)
        some: dict[int, tuple[float, Event, SigmaRule]] = {}
        more = 0
        for when, e, r, inner in behind:
            if inner is not None:                                      # the events behind that
                more += inner.count - len(inner._behind)
                for x, its in inner._behind:
                    some.setdefault(id(x), (x.when.timestamp() if x.when else when, x, its))
            else:
                some.setdefault(id(e), (when, e, r))
        ordered = sorted(some.values(), key=lambda x: x[0])
        b.count = len(ordered) + more
        b._behind.extend((e, r) for _, e, r in ordered)
        b.first = min((e.when for _, e, _ in ordered if e.when), default=b.first)
        b.first = min([b.first, *(x[3].first for x in behind if x[3] is not None)])
        return b


def _put(times: "deque[float]", when: float, most: int) -> None:
    """Add a time where it belongs, and keep only the latest."""
    late = []
    while times and times[-1] > when:
        late.append(times.pop())
    times.append(when)
    times.extend(reversed(late))
    while len(times) > most:
        times.popleft()


def _put_number(numbers: "deque[tuple[float, float]]", when: float, n: float) -> None:
    late = []
    while numbers and numbers[-1][0] > when:
        late.append(numbers.pop())
    numbers.append((when, n))
    numbers.extend(reversed(late))


def _put_value(values: dict[Any, tuple[float, str, _Item]], key: Any, new: tuple[float, str, _Item], most: int) -> None:
    """Note the last time of a value, and keep only the latest, in order."""
    was = values.pop(key, None)
    if was is not None and was[0] > new[0]:
        new = was
    newest = next(reversed(values.values()))[0] if values else new[0]
    values[key] = new
    if new[0] < newest:
        ordered = sorted(values.items(), key=lambda x: x[1][0])
        values.clear()
        values.update(ordered)
    while len(values) > most:
        del values[next(iter(values))]


def _add(b: Burst, item: _Item) -> None:
    _, event, rule, _ = item
    b.count += 1
    b._behind.append((event, rule))
    if event.when and (b.event.when is None or event.when >= b.event.when):
        b.event = event


class Correlator:
    """Tries rules over several events. :class:`~hearthglyph.bench.detect.Detector` has one, and tells it which rules about one event each event fitted.

    :param rules: the rules whose finds are wanted. Those that they go by are looked after too
    """

    def __init__(self, rules: Iterable[SigmaCorrelation]) -> None:
        self._aloud = {id(r) for r in rules}
        self._watches: list[_Watch] = []                               # each after those it goes by
        self.goes_by: set[int] = set()                                 # the id() of every rule about one event that matters here
        self.without_time = 0
        known: set[int] = set()

        def put(rule: SigmaCorrelation) -> None:
            if id(rule) in known:
                return
            known.add(id(rule))
            for x in rule.of:
                if isinstance(x, SigmaCorrelation):
                    put(x)
                else:
                    self.goes_by.add(id(x))
            self._watches.append(_Watch(rule))
        for r in rules:
            put(r)

    @property
    def waiting(self) -> bool:
        """Whether something is only waiting for its time to be over."""
        return any(w.ends and w.groups for w in self._watches)

    def add(self, when: float, event: Event, rules: Iterable[SigmaRule]) -> list[Burst]:
        """What an event completes, or adds to. They have to come in order of time, or nearly.

        :param when: its time, in seconds since 1970
        :param rules: the rules about one event that it fitted
        """
        items: dict[int, list[_Item]] = {id(r): [(when, event, r, None)] for r in rules}
        look = _Look(event)
        out: list[Burst] = []
        for w in self._watches:
            some = [(n, item) for n, r in enumerate(w.rule.of) for item in items.get(id(r), ())]
            got = w.add(some, look) if some else w.quiet(when) if w.ends else []
            if got and not w.ends:
                items[id(w.rule)] = [(when, event, b._behind[-1][1], b) for b in got]
            if id(w.rule) in self._aloud:
                out += got
        return out

    def finish(self) -> list[Burst]:
        """What can only be told now that there are no more events."""
        return [b for w in self._watches for b in w.finish() if id(w.rule) in self._aloud]

    @property
    def notes(self) -> list[str]:
        """What kept the rules from doing all they could."""
        out = []
        for w in self._watches:
            for index, (placed, unplaced) in w.tally.items():
                if unplaced and not placed:
                    what = "which it counts" if index < 0 else "which it puts them together by"
                    out.append(f"{w.rule.title}: none of the {unplaced:,} event{'s' * (unplaced != 1)} {f'of {w.rule.of[index].title!r} ' if index >= 0 else ''}says {w.missing[index]}, {what}")
            if w.crowded:
                out.append(f"{w.rule.title}: there was too much going on at a time to keep all of it")
        if self.without_time:
            out.append(f"{self.without_time:,} event{'s' * (self.without_time != 1)} without a time couldn't count for rules over several events")
        return out
