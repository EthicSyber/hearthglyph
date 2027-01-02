"""A detection rule tried on a sample of your logs while it's being written: what it finds, how often it would go off, and whether that's too often to be of use.

::

    sample = log_sample()                                      # what's in the store, or this computer's own log
    rules, _ = parse_rules(Path("mine.yml").read_text(encoding="utf-8"))
    got = try_rules(rules, sample.events)
    for one in got.tried:
        print(one.rule.title, one.said, one.warnings)

:func:`rule_from_event` writes a rule to start from that finds an event, and :func:`leave_out` adds an exception to a rule's text. :mod:`hearthglyph.bench.detectedit` is the editor that
uses them. Logs are only read.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable, Sequence

from ..term.yamlfile import YamlError, parse_yaml
from .alerts import _same
from .correlate import Burst, Hit
from .detect import Detector, Found
from .logs import COLUMNS, Event, Reading, one_line, read_logs
from .sigma import SigmaCorrelation, SigmaError, SigmaRule, _Look, _span, parse_rules

if TYPE_CHECKING:
    from .logformat import LogFormat

__all__ = ["log_sample", "try_rules", "RuleTrial", "TriedRule", "LeftOut", "exceptions", "leave_out", "rule_from_event"]

_MOST = 20_000                                                         # events in a sample
_MANY_ALERTS, _MANY_EVENTS = 10, 200                                   # in a day
_A_DAY = 86_400.0


def log_sample(logs: "Sequence[str | os.PathLike[str]]" = (), store: "str | os.PathLike[str] | None" = None, most: int = _MOST, formats: "Sequence[LogFormat] | None" = None) -> Reading:
    """Events to try rules on, the latest ``most``: those of files, or else those in the store, or if nothing is there, those of this computer's own log. Its first note says where they're from.

    :param logs: files and folders
    :param store: the store's file (this account's own unless you say)
    :raises LogError: they can't be read
    """
    if logs:
        got = read_logs(logs, most=most, formats=formats)
        where = one_line(", ".join(os.path.basename(os.fspath(x)) or os.fspath(x) for x in logs), 60)
    else:
        from .logstore import LogStore, store_path
        got = Reading()
        if os.path.exists(store or store_path()):
            with LogStore(store or None, create=False) as there:
                got = there.read(most=most)
        where = "the store"
        if not got.events and not store:
            from .ownlog import read_own_log
            got, where = read_own_log(most=most), "this computer's own log"
    got.notes.insert(0, where)
    return got


@dataclass
class TriedRule:
    """What came of trying one rule: how many of the events are of the kind it's for (``looked``), what it ``found``, and how many ``alerts`` that would have been, as the same thing again
    within a day is one alert. ``seconds`` is how long the sample is, from its first event to its last."""
    rule: SigmaRule
    looked: int = 0
    found: Found = field(default_factory=lambda: Found(SigmaRule("")))
    alerts: int = 0
    seconds: float = 0.0
    gave_up: str = ""
    _last: dict[str, float] = field(default_factory=dict, repr=False)

    def _add(self, hit: Hit) -> None:
        self.found.add(hit)
        if hit.again:
            return
        same, when = _same(hit), hit.event.when.timestamp() if hit.event.when else 0.0
        if same not in self._last or when - self._last[same] > _A_DAY:
            self.alerts += 1
        self._last[same] = max(when, self._last.get(same, 0.0))

    def a_day(self, n: int) -> "float | None":
        """How many that is in a day. None if the sample is shorter than an hour, which is too short to say."""
        return n / max(self.seconds / _A_DAY, 1.0) if self.seconds >= _A_DAY else n * _A_DAY / self.seconds if self.seconds >= 3600 else None

    @property
    def said(self) -> str:
        """What came of it, in a line."""
        together = isinstance(self.rule, SigmaCorrelation)
        span = f" in {_span(self.seconds)}" if self.seconds >= 1 else ""
        if self.gave_up:
            return self.gave_up
        if not self.looked:
            return f"Not tried: it's for {self.rule.for_log}, and there's nothing of that kind here"
        n = self.found.count
        if not n:
            return f"Nothing found{span}, in {self.looked:,} event{'s' * (self.looked != 1)} of the kind it's for"
        return (f"It goes off {n:,} time{'s' * (n != 1)}{span}" + ("" if together else f", for {n:,} of {self.looked:,} events of its kind")
                + (f": {self.alerts:,} alert{'s' * (self.alerts != 1)}, as the same thing again within a day is one" if self.alerts != n else ""))

    @property
    def warnings(self) -> list[str]:
        """Why it would go off too often to be of use."""
        out = []
        n, looked = self.found.count, self.looked
        if not isinstance(self.rule, SigmaCorrelation) and n >= 20 and n * 4 >= looked:
            out.append("It finds every event of its kind, so it says nothing about any of them" if n == looked else
                       f"It finds {100 * n // looked}% of the events of its kind: that's what usually happens here, not what stands out")
        alerts, times = self.a_day(self.alerts), self.a_day(n)
        if alerts is not None and alerts > _MANY_ALERTS and self.alerts >= _MANY_ALERTS:
            out.append(f"It would raise about {alerts:,.0f} alerts a day, and nobody looks at that many")
        elif times is not None and times > _MANY_EVENTS and not out:
            out.append(f"It would go off about {times:,.0f} times a day, so its alerts would never be quiet")
        return out


class RuleTrial:
    """Rules being tried on events, a few at a time, so that a screen can go on meanwhile: call :meth:`go` until it's ``done``. ``tried`` has a :class:`TriedRule` for each rule that can
    find something by itself.

    :param rules: what :func:`~hearthglyph.bench.sigma.parse_rules` gave
    :param events: the events, in order of time
    """

    def __init__(self, rules: Iterable[SigmaRule], events: Sequence[Event]) -> None:
        self.events = events
        self.at = 0
        self.done = False
        self._detector = Detector(rules)
        times = [e.when for e in events if e.when is not None]
        seconds = (max(times) - min(times)).total_seconds() if times else 0.0
        self.tried = [TriedRule(r, found=Found(r), seconds=seconds) for r in self._detector.rules]
        self._by = {id(x.rule): x for x in self.tried}

    def go(self, most: int = 500) -> None:
        """Try them on the next events."""
        if self.done:
            return
        some = self.events[self.at:self.at + most]
        for e in some:
            for x in self.tried:
                x.looked += x.rule.is_for(e)
            for hit in self._detector.check(e):
                self._by[id(hit.rule)]._add(hit)
        self.at += len(some)
        if self.at >= len(self.events):
            for hit in self._detector.finish():
                self._by[id(hit.rule)]._add(hit)
            for x in self.tried:
                x.gave_up = self._detector.given_up.get(x.rule.key, "")
            self.done = True


def try_rules(rules: Iterable[SigmaRule], events: Sequence[Event]) -> RuleTrial:
    """Try rules on events, all at once."""
    out = RuleTrial(rules, events)
    while not out.done:
        out.go()
    return out


# ------------------------------------------------------------------ exceptions
@dataclass(frozen=True)
class LeftOut:
    """Something that could be left out of what a rule finds: a ``field`` with a ``value``, which ``count`` of the events it found have, out of ``of``."""
    field: str
    value: str
    count: int
    of: int

    @property
    def text(self) -> str:
        """It in words."""
        return f"{self.field} is {one_line(self.value, 90)}: {self.count:,} of {self.of:,}"


_FIELDS = ("Image", "ParentImage", "User", "Computer", "TargetFilename")
_NEVER = {"time", "level", "log", "message", "pid", "port", "what", "event", "EventID", "record", "raw", "ProcessId", "ProcessID", "ParentProcessId", "ProcessGuid", "ParentProcessGuid", "LogonId",
          "LogonGuid", "UtcTime", "RuleName", "NewProcessId", "SubjectLogonId", "TargetLogonId", "seq", "ses", "ppid"}


def _counted(hit: Hit) -> tuple[Event, SigmaRule]:
    """The latest event of something found, and the rule about one event that found it."""
    if isinstance(hit, Burst) and hit._behind:
        return next(((e, r) for e, r in reversed(hit._behind) if e is hit.event), hit._behind[-1])
    return hit.event, hit.rule


def exceptions(found: Found, hit: "Hit | None" = None) -> list[LeftOut]:
    """What could be left out, going by one of the things a rule found (the latest unless you say): what's the same in most of them first. What's the same in all of them is last, as nothing
    would be left."""
    hits = list(found.hits)
    if not hits:
        return []
    event, rule = _counted(hit or hits[-1])
    source = rule._source
    if source is None:
        return []
    looks = [_Look(e) for e, r in map(_counted, hits) if r is rule]
    here = _Look(event)
    out: dict[str, LeftOut] = {}
    for name in dict.fromkeys((*_FIELDS, *(x for x in COLUMNS), *event.more)):
        if name in _NEVER or not isinstance(name, str) or not re.fullmatch(r"[\w.-]+(?: [\w.-]+)*", name):
            continue
        some = here.lower(source, name)
        if len(some) != 1 or not some[0] or len(some[0]) > 300 or not some[0].isprintable() or some[0] in out:
            continue
        value = str(here.values(source, name)[0])
        out[some[0]] = LeftOut(name, value, sum(some[0] in x.lower(source, name) for x in looks), len(looks))
    return sorted(out.values(), key=lambda x: (x.count == x.of, -x.count))


def _quoted(value: str) -> str:
    """A value for a rule's text, in which nothing stands for anything else."""
    plain = "".join("\\" + c if c in "*?" or c == "\\" and value[n + 1:n + 2] in ("\\", "*", "?") and value[n + 1:n + 2] else c for n, c in enumerate(value))
    return "'" + plain.replace("'", "''") + "'"


def _documents(lines: Sequence[str]) -> list[tuple[int, int]]:
    """Where each document in a YAML text begins, and where it ends."""
    marks = [-1, *(n for n, x in enumerate(lines) if x.startswith("---") and (len(x) == 3 or x[3] in " \t")), len(lines)]
    return [(a + 1, b) for a, b in zip(marks, marks[1:])]


def _says(lines: Sequence[str], where: tuple[int, int]) -> dict[str, Any]:
    try:
        got = parse_yaml("\n".join(lines[where[0]:where[1]]))
    except YamlError:
        return {}
    return got if isinstance(got, dict) else {}


def _document_of(lines: Sequence[str], rule: SigmaRule) -> "tuple[int, int] | None":
    for where in _documents(lines):
        doc = _says(lines, where)
        if str(doc.get("title") or doc.get("name") or "").strip() == rule.title and str(doc.get("id") or "") == rule.id:
            return where
    return None


def leave_out(text: str, rule: SigmaRule, one: LeftOut) -> str:
    """A rule's text with an exception added: what has that value in that field isn't found any more.

    :param text: the file, which can have other rules in it
    :param rule: the rule, as it was read from that text
    :raises SigmaError: it's written in a way that this can't add to
    """
    sorry = SigmaError("this rule is written in a way that can't be added to by itself", hint="write the exception under detection, and add: and not its name, to the condition")
    lines = text.split("\n")
    where = _document_of(lines, rule)
    if where is None:
        raise sorry
    at = [n for n in range(*where) if re.match(r"[ \t]+condition:[ \t]*[^\s|>\[{#&*!]", lines[n])]
    if len(at) != 1 or not isinstance(rule.detection.get("condition"), str):
        raise sorry
    line = lines[at[0]]
    lead = line[:len(line) - len(line.lstrip())]
    name, n = "usual", 2
    while name in rule.detection:
        name, n = f"usual{n}", n + 1
    said = " ".join(rule.detection["condition"].split())
    whole = f"({said})" if re.search(r"(?:^|\s)or(?:\s|$)", said, re.IGNORECASE) else said
    lines[at[0]:at[0] + 1] = [f"{lead}{name}:", f"{lead * 2}{one.field}: {_quoted(one.value)}", f"{lead}condition: {whole} and not {name}"]
    out = "\n".join(lines)
    try:
        parse_rules(out)
        doc = _says(lines, _document_of(lines, rule) or (0, 0))
        if name not in doc["detection"] or not str(doc["detection"]["condition"]).endswith("not " + name):
            raise sorry
    except (SigmaError, KeyError, TypeError):
        raise sorry from None
    return out


# ------------------------------------------------------------ a rule to start from
def _header(title: str, description: str) -> str:
    return (f"title: {title}\nid: {uuid.uuid4()}\nstatus: experimental\ndescription: {description}\ndate: {_dt.date.today().isoformat()}\n")


def rule_from_event(event: Event) -> str:
    """A rule to start from that finds an event, and others like it: of the same log, in which the same happened, or by the same program with the same number, or that begin with the same
    words. What it's about, such as the user and the address, is there as comments."""
    look: list[str] = []
    title = "Something happened"
    if event.what:
        look.append(f"what: {_quoted(event.what)}")
        title = event.what.replace("-", " ").capitalize()
    if "event" in event.more and not event.what:
        look.append(f"event: {_quoted(str(event.more['event']))}")
        title = f"Event {one_line(str(event.more['event']), 20)}" + (f" from {one_line(event.program, 40)}" if event.program else "")
    if event.program and (not event.what or event.what.startswith("program")):
        look.append(f"program: {_quoted(event.program)}")
        title = title if look[0].startswith(("what", "event")) else f"{one_line(event.program, 40)} said something"
    if not event.what and "event" not in event.more:
        words = re.split(r"[\d\n\r\"']", event.message.strip(), maxsplit=1)[0].strip()[:60]
        if len(words) >= 4:
            look.append(f"message|startswith: {_quoted(words)}")
    look = [x for x in look if x.isprintable()]
    if not look:
        words = max(("".join(c if c.isprintable() else "\n" for c in event.message)).split("\n"), key=len).strip()[:60]
        look.append(f"message|contains: {_quoted(words)}" if words else f"host: {_quoted(event.host)}" if event.host and event.host.isprintable() else "message: null")
    more = []
    for name in dict.fromkeys(("user", "address", "host", *_FIELDS, "CommandLine", "exe", "command")):
        v = getattr(event, name) if name in ("user", "address", "host") else event.more.get(name)
        if v and str(v).isprintable() and len(str(v)) <= 300 and not any(x.startswith(name + ":") for x in look):
            more.append(f"    # {name}: {_quoted(str(v))}\n")
    lines = "".join(f"    {x}\n" for x in look)
    title = re.sub(r"[^\w .,()-]", " ", title).strip() or "Something happened"
    return (_header(title, "What it means, and what to do about it.") + "logsource:\n  product: hearthglyph" + (f"\n  service: {_quoted(event.log.lower())}" if event.log and event.log.isprintable() else "")
            + f"\ndetection:\n  found:\n{lines}" + ("    # Take the # away from what matters too:\n" + "".join(more) if more else "") + "  condition: found\nfalsepositives:\n  - What else could set it off\nlevel: medium\n")
