"""Detection rules tried on logs: which rules found something, in which events, and why.

::

    rules = read_rules(["rules/"])
    got = detect_logs(["security.evtx", "/var/log/auth.log"], rules)
    for found in got.found:
        print(found.rule.level, found.rule.title, found.count)
        for hit in found.hits:
            print("  ", hit.event.when, [str(x) for x in hit.why])

A rule over several events finds them together: a hit is a :class:`~hearthglyph.bench.correlate.Burst` then, with the events behind it. The rules are Sigma's (:mod:`hearthglyph.bench.sigma`), and the logs any that :mod:`hearthglyph.bench.logs` reads. Nothing is changed.
"""
from __future__ import annotations

import csv
import datetime as _dt
import heapq
import io
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Iterator, Sequence

from ..term.logs import compile_query
from ..term.patterns import PatternError
from .correlate import Burst, Correlator, Hit
from .coverage import Coverage, _coverage, _Seen
from .firewall import _spreadsheet_safe
from .logs import COLUMNS, LEVELS, Event, LogError, LogFile, Reading, _files_in, _fits
from .sigma import RULE_LEVELS, RuleFiles, SigmaCorrelation, SigmaRule, _kinds, _Look

if TYPE_CHECKING:
    from .logformat import LogFormat

__all__ = ["Detector", "Found", "Detections", "detect_logs", "detect_events", "detections_csv"]

_KEEP = 1000
_HOLD = 50_000                                                         # events kept back to be put in order of time


@dataclass
class Found:
    """What one rule found: how many events (``count``), or how many times if it's about several events together, the latest of them (``hits``, in order of
    time), and when the first and last were."""
    rule: SigmaRule
    count: int = 0
    hits: "deque[Hit]" = field(default_factory=lambda: deque(maxlen=_KEEP))
    first: _dt.datetime | None = None
    last: _dt.datetime | None = None
    hosts: dict[str, int] = field(default_factory=dict)

    def add(self, hit: Hit) -> None:
        """Count one more, and keep it. One that's come back with more events is there already."""
        if not hit.again:
            self.count += 1
            self.hits.append(hit)
        event = hit.event
        if event.when is not None:
            self.first = min(self.first or event.when, event.when, *([hit.first] if isinstance(hit, Burst) else []))
            self.last = max(self.last or event.when, event.when)
        for e in [event] if hit.again or not isinstance(hit, Burst) else hit.events:
            if e.host and (e.host in self.hosts or len(self.hosts) < 1000):
                self.hosts[e.host] = self.hosts.get(e.host, 0) + 1


class Detector:
    """Tries rules on events, one at a time. Each rule is only tried on events of the kind it's for, which is what makes thousands of rules quick.

    :param rules: the rules
    :param at_least: leave out rules that are less serious than this: one of ``informational low medium high critical``
    :param hold: for rules over several events, how many of their events to keep back, so that they can be put in order of time. 0 if they come in order, or nearly
    """

    def __init__(self, rules: Iterable[SigmaRule], at_least: str = "", hold: int = 0) -> None:
        lowest = RULE_LEVELS.index(at_least) if at_least else 0
        given = list(rules)
        silent = {id(x) for r in given if isinstance(r, SigmaCorrelation) and not r.generate for x in r.of}
        #: The rules that can find something, and those that are only there for rules over several events.
        self.rules = [r for r in given if r.seriousness >= lowest and id(r) not in silent]
        self.only_for_others = [r for r in given if id(r) in silent]
        self.given_up: dict[str, str] = {}                             # rules that took too long, and what they said
        self.seen: set[tuple[str, Any]] = set()                        # the kinds of event there were that some rule is for
        self.computers: dict[str, _Seen] = {}                          # and all the kinds each computer had
        self._together = Correlator([r for r in self.rules if isinstance(r, SigmaCorrelation)])
        self._aloud = {id(r) for r in self.rules}
        wanted = {id(r): r for r in (*self.rules, *(x for r in self.rules if isinstance(r, SigmaCorrelation) for x in r.bases)) if not isinstance(r, SigmaCorrelation)}
        self._all = list(wanted.values())
        self.hold = hold
        self._held: list[tuple[float, int, Event, list[SigmaRule]]] = []
        self._count = 0
        self._upto = float("-inf")
        self.late = 0                                                  # events that came too late to be put in order
        # the rules for each kind of event: those to try on all of them, and those that want a file's name in some field, by that name
        self._for: dict[tuple[str, Any], tuple[list[int], dict[tuple[Any, str], dict[str, list[int]]]]] = {}
        for n, rule in enumerate(self._all):
            source, tails = rule._source, rule._whole.tails()
            assert source is not None
            for kind in source.kinds:
                always, named = self._for.setdefault(kind, ([], {}))
                if tails is None:
                    always.append(n)
                for name, tail in tails or ():
                    named.setdefault((source.names, name), {}).setdefault(tail, []).append(n)

    def check(self, event: Event, now: float | None = None) -> list[Hit]:
        """What an event is found by: a :class:`~hearthglyph.bench.correlate.Hit` for each rule it fits, and a :class:`~hearthglyph.bench.correlate.Burst` for each rule
        over several events that it was the last one needed for, or adds to. With ``hold``, those come later, and the last of them from :meth:`finish`.

        :param now: the time it is, in seconds since 1970, if events come as they happen: one computer's clock that's ahead doesn't make the others' events too old then
        """
        return self._check(event, self._fitting(event), now)

    def remind(self, event: Event, now: float | None = None) -> "list[Burst]":
        """Count an event that was checked before, for rules over several events only: after a restart, that's how they know again what there was."""
        return [h for h in self._check(event, self._fitting(event, self._together.goes_by), now) if isinstance(h, Burst)] if self._together.goes_by else []

    def tick(self, now: float) -> "list[Burst]":
        """Say what time it is, in seconds since 1970, when nothing happens: some rules over several events wait for their time to be over."""
        return self._together.add(now, Event(), ()) if self._together.waiting else []

    def _check(self, event: Event, fitting: list[SigmaRule], now: float | None) -> list[Hit]:
        out: list[Hit] = [Hit(r, event) for r in fitting if id(r) in self._aloud]
        counted = [r for r in fitting if id(r) in self._together.goes_by]
        if not counted and not self._together.waiting:
            return out
        if event.when is None:
            self._together.without_time += bool(counted)
            return out
        when = event.when.timestamp()
        if now is not None:
            when = min(when, now)
        if not self.hold:
            return out + self._together.add(when, event, counted)
        if counted:
            if when < self._upto:                                      # too late to go in its place: what's held is the end of something, and this is the beginning of another
                out += self._rest()
                self.late += 1
            self._count += 1
            heapq.heappush(self._held, (when, self._count, event, counted))
            if len(self._held) > self.hold:
                out += self._next()
        return out

    def _next(self) -> "list[Burst]":
        when, _, event, rules = heapq.heappop(self._held)
        self._upto = when
        return self._together.add(when, event, rules)

    def _rest(self) -> "list[Burst]":
        out: dict[int, Burst] = {}
        new: set[int] = set()
        while self._held:
            for b in self._next():                                     # the same one comes back each time something is added to it
                out[id(b)] = b
                if not b.again:
                    new.add(id(b))
        for b in out.values():
            b.again = id(b) not in new
        self._upto = float("-inf")
        return list(out.values())

    def finish(self) -> "list[Burst]":
        """What was still kept back, and what can only be told at the end: call it when there are no more events."""
        return self._rest() + self._together.finish()

    @property
    def notes(self) -> list[str]:
        """What kept rules over several events from doing all they could."""
        out = self._together.notes
        if self.late:
            out.append("there were too many events to put them all in order of time, so a rule over several events may have missed some that are in different files")
        return out

    def _fitting(self, event: Event, only: "set[int] | None" = None) -> list[SigmaRule]:
        look: _Look | None = None
        some: set[int] = set()
        kinds = tuple(_kinds(event))
        computer = self.computers.get(event.host)
        if computer is None:                                           # a name can be anything that somebody sends
            computer = self.computers.setdefault(event.host if len(self.computers) < 1000 else "", _Seen())
        computer.add(event, [k for k in kinds if k[0] != "program" or k in self._for])
        for kind in kinds:
            there = self._for.get(kind)
            if there is None:
                continue
            self.seen.add(kind)
            look = look or _Look(event)
            some.update(there[0])
            for (names, name), tails in there[1].items():
                for value in look.lower_by(names, name):
                    some.update(tails.get(value.rpartition("\\")[2], ()))
        out: list[SigmaRule] = []
        for n in sorted(some):
            rule = self._all[n]
            if only is not None and id(rule) not in only or self.given_up and rule.key in self.given_up:
                continue
            try:
                if rule.fits(look):                                    # type: ignore[arg-type]
                    out.append(rule)
            except PatternError as e:
                self.given_up[rule.key] = f"{rule.title}: {e.message}, so it isn't used any more"
        return out

    @property
    def without(self) -> list[SigmaRule]:
        """The rules that had nothing to look at: there was no event of the kind they're for."""
        def nothing(r: SigmaRule) -> bool:
            if isinstance(r, SigmaCorrelation):
                return sum(not nothing(x) for x in r.of) < (r.least if r.kind.startswith("temporal") else 1)
            return not any(k in self.seen for k in (r._source.kinds if r._source else ()))
        return [r for r in self.rules if nothing(r)]


@dataclass
class Detections:
    """What came of trying rules on logs: what each rule ``found``, the most serious first. ``read`` is how many events there were, ``tried`` how many rules,
    ``without`` the rules for which there was no event of their kind, and ``only_for_others`` those that only count for rules over several events. ``not_used`` are the rules that can't be read, as in
    :class:`~hearthglyph.bench.sigma.RuleFiles`, and ``problems`` what else went wrong."""
    found: list[Found] = field(default_factory=list)
    read: int = 0
    tried: int = 0
    without: list[SigmaRule] = field(default_factory=list)
    only_for_others: list[SigmaRule] = field(default_factory=list)
    not_used: list[tuple[str, str, str]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    files: list[LogFile] = field(default_factory=list)
    here: str = ""                                                     # the computer that events without a name are from, if it's known
    _rules: list[SigmaRule] = field(default_factory=list, repr=False)
    _computers: dict[str, _Seen] = field(default_factory=dict, repr=False)

    @property
    def coverage(self) -> Coverage:
        """Which rules can work on each computer there were events from, and what to turn on for the rest."""
        return _coverage(self._computers, self._rules, self.reasons, self.here)

    @property
    def count(self) -> int:
        """How many times a rule found something."""
        return sum(f.count for f in self.found)

    @property
    def reasons(self) -> list[tuple[str, int]]:
        """Why rules can't be used, and how many each reason keeps out, the commonest first."""
        return RuleFiles(not_used=self.not_used).reasons

    @property
    def summary(self) -> str:
        """In a line."""
        def many(n: int, one: str) -> str:
            return f"{n:,} {one}{'s' * (n != 1)}"
        return f"{many(self.tried, 'rule')} tried on {many(self.read, 'event')}: " + (f"{many(len(self.found), 'rule')} found something" if self.found else "nothing found")


def detect_events(events: Iterable[Event], rules: "RuleFiles | Sequence[SigmaRule]", at_least: str = "") -> Detections:
    """Try rules on events, from anywhere.

    :param rules: what :func:`~hearthglyph.bench.sigma.read_rules` gives, or only its rules
    :param at_least: leave out rules that are less serious than this: one of ``informational low medium high critical``
    """
    files = rules if isinstance(rules, RuleFiles) else RuleFiles(rules=list(rules))
    detector = Detector(files.rules, at_least, _HOLD)
    out = Detections(tried=len(detector.rules), not_used=list(files.not_used), notes=list(files.notes), problems=list(files.problems))
    found: dict[int, Found] = {}

    def add(hits: "Iterable[Hit]") -> None:
        for hit in hits:
            got = found.get(id(hit.rule))
            if got is None:
                got = found[id(hit.rule)] = Found(hit.rule)
            got.add(hit)
    for e in events:
        out.read += 1
        add(detector.check(e))
    add(detector.finish())
    long_ago = _dt.datetime(1, 1, 2, tzinfo=_dt.timezone.utc)
    for f in found.values():
        f.hits = deque(sorted(f.hits, key=lambda h: h.event.when or long_ago), maxlen=_KEEP)
    out.found = sorted(found.values(), key=lambda f: (-f.rule.seriousness, -f.count, f.rule.title))
    out.without, out.only_for_others = detector.without, detector.only_for_others
    out.notes += detector.notes
    out._rules, out._computers = detector.rules, detector.computers
    out.problems += detector.given_up.values()
    return out


def detect_logs(paths: "Sequence[str | Path | LogFile] | Reading", rules: "RuleFiles | Sequence[SigmaRule]", at_least: str = "", where: str = "", since: _dt.datetime | None = None,
                until: _dt.datetime | None = None, zone: _dt.tzinfo | None = None, formats: "Sequence[LogFormat] | None" = None) -> Detections:
    """Try rules on logs of any kind. However long they are, only what the rules find is kept.

    :param paths: files and folders of them, or what's been read already
    :param rules: what :func:`~hearthglyph.bench.sigma.read_rules` gives, or only its rules
    :param at_least: leave out rules that are less serious than this: one of ``informational low medium high critical``
    :param where: only try them on events that fit a filter, as for :func:`~hearthglyph.bench.logs.read_logs`
    :param since: only on what happened then or later (events without a time are left out)
    :param until: only on what happened before
    :param zone: the time zone of times that don't say theirs (this computer's unless you say)
    :param formats: formats of your own to read the files with, as for :class:`~hearthglyph.bench.logs.LogFile`
    :raises LogError: a file that's named can't be read. In a folder it's a problem, and the rest are read
    :raises QueryError: the filter can't be read, or names a field that no event has
    """
    fits = _fits(where)
    names: dict[str, None] = dict.fromkeys(COLUMNS)
    some = False
    problems: list[str] = []
    files: list[LogFile] = []

    def events() -> Iterator[Event]:
        if isinstance(paths, Reading):
            yield from paths.events
            return
        for log, named in _files_in(paths, zone, problems, formats):
            try:
                yield from log
            except LogError as e:
                if named and not log.count:
                    raise
                problems.append(e.message)
                if not log.count:
                    continue
            if log.damaged:
                problems.append(log.trouble)
            files.append(log)

    def wanted() -> Iterator[Event]:
        nonlocal some
        for e in events():
            some = True
            if where and e.more:
                names.update(dict.fromkeys(e.more))
            if (since is not None or until is not None) and (e.when is None or since is not None and e.when < since or until is not None and e.when >= until):
                continue
            if fits(e):
                yield e
    out = detect_events(wanted(), rules, at_least)
    if where.strip() and some:
        compile_query(where, list(names), {"level": LEVELS})           # now that they're known: a misspelt field is worth saying
    out.files = files
    out.problems = problems + out.problems + (list(paths.problems) if isinstance(paths, Reading) else [])
    out.notes += paths.notes if isinstance(paths, Reading) else []
    return out


def detections_csv(got: Detections) -> str:
    """What was found as CSV: a row for each event that a rule fitted, or for each time that several did together."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["time", "level", "rule", "rule_id", "rule_author", "host", "user", "address", "message", "why"])
    for f in got.found:
        for h in f.hits:
            e = h.event
            about = (e.host, e.user, e.address, e.message, "; ".join(str(x) for x in h.why))
            if isinstance(h, Burst):                                   # only what's the same in all of them
                about = (*(next(iter(some)) if len(some := {getattr(x, k) for x in h.events}) == 1 else "" for k in ("host", "user", "address")), h.text, f.rule.condition)   # type: ignore[assignment]
            w.writerow([e.when.isoformat() if e.when else "", *map(_spreadsheet_safe, (f.rule.level, f.rule.title, f.rule.id, f.rule.author, *about))])
    return out.getvalue()
