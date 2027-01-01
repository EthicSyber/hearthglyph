"""Which detection rules can work on each computer: what kinds of event its logs have, what the rules want, and what to turn on for the rest.

::

    got = detect_logs(["security.evtx"], read_rules(["rules/"]))
    for computer in got.coverage.computers:
        print(computer.name, computer.works, "of", computer.rules)
        for step in computer.steps:
            print(step.title, step.gains, step.commands)

It goes by what's in the logs, so nothing is asked of a computer, and nothing is ever turned on: the commands are for you to run, or not. Some of them make a
computer write down much more about whoever uses it, passwords that are typed in commands among it, and each says so.
"""
from __future__ import annotations

import datetime as _dt
import ipaddress
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .sigma import _CHANNELS, _WEB_LOGS, SigmaCorrelation, SigmaRule, _Look, _Source
from .logs import Event

__all__ = ["Coverage", "ComputerCoverage", "KindCoverage", "Step", "coverage_lines"]

_SYSMON, _SECURITY = _CHANNELS["sysmon"][0].lower(), "security"
_SCRIPTS = (_CHANNELS["powershell"][0].lower(), 4104)
_COMMANDS = (_SCRIPTS[0], 4103)                                        # which isn't written down unless it's asked for
_WITH_WORDS, _ALL_SCRIPTS = ("4688 with its command line", None), ("4104 of every script", None)
# what only Sysmon says of a program that starts
_NOT_IN_4688 = {"originalfilename", "hashes", "imphash", "md5", "sha1", "sha256", "company", "description", "product", "fileversion", "parentcommandline", "parentuser",
                "currentdirectory", "terminalsessionid", "logonguid", "processguid", "parentprocessguid"}
_SYSTEMS = {"windows": "Windows", "linux": "Linux", "mac": "macOS", "": ""}
_PLAIN = "Whoever can read that log can read them, on this computer and wherever it's sent."


@dataclass
class Step:
    """Something to turn on: the ``title``, how many rules can work once it is (``gains``), what it does and what to know first (``about``), the
    ``commands`` that do it, each with the ones that undo it in ``undo``, and where it's ``explained``."""
    title: str
    gains: int
    about: str
    commands: list[str] = field(default_factory=list)
    undo: list[str] = field(default_factory=list)
    explained: str = ""


@dataclass
class KindCoverage:
    """The rules for one kind of event: how many can work (``works``), how many could but their log hasn't had what they look at yet (``waiting``), and how many can't (``cannot``)."""
    name: str
    works: int = 0
    waiting: int = 0
    cannot: int = 0


@dataclass
class ComputerCoverage:
    """One computer: its ``name`` ("" if its logs don't say), its ``system``, how many ``events`` it had, from ``first`` to ``last``, how the rules for each
    kind of event do (``kinds``), and what to turn on (``steps``), the most useful first."""
    name: str
    system: str = ""
    events: int = 0
    first: _dt.datetime | None = None
    last: _dt.datetime | None = None
    kinds: list[KindCoverage] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    note: str = ""

    @property
    def works(self) -> int:
        """How many rules can work: there's been an event they could look at."""
        return sum(k.works for k in self.kinds)

    @property
    def waiting(self) -> int:
        """How many have their log, but what they look at wasn't in it: it may never have happened, or not be written down."""
        return sum(k.waiting for k in self.kinds)

    @property
    def rules(self) -> int:
        """How many rules are for this kind of computer."""
        return sum(k.works + k.waiting + k.cannot for k in self.kinds)

    @property
    def summary(self) -> str:
        """In a line."""
        name = (self.name or "a computer its log doesn't name") + (f" ({_SYSTEMS[self.system]})" if self.system else "")
        if not self.rules:
            return f"{name}: none of the rules is for it"
        return f"{name}: {self.works:,} of {self.rules:,} rules can work" + (f", and {self.waiting:,} more have their log, but it hasn't had what they look at" if self.waiting else "")


@dataclass
class Coverage:
    """Every one of the ``computers`` there were events from, those with the most events first."""
    computers: list[ComputerCoverage] = field(default_factory=list)

    def to_dict(self) -> list[dict[str, Any]]:
        """It all, ready for JSON."""
        return [{"computer": c.name, "system": _SYSTEMS[c.system], "events": c.events, "first": c.first.isoformat() if c.first else None, "last": c.last.isoformat() if c.last else None,
                 "rules": c.rules, "works": c.works, "waiting": c.waiting, "kinds": [vars(k) for k in c.kinds], "steps": [vars(s) for s in c.steps], "note": c.note} for c in self.computers]


class _Seen:
    """What kinds of event one computer had."""
    __slots__ = ("kinds", "events", "first", "last")

    def __init__(self) -> None:
        self.kinds: Counter[tuple[str, Any]] = Counter()
        self.events = 0
        self.first: _dt.datetime | None = None
        self.last: _dt.datetime | None = None

    def add(self, e: Event, kinds: Iterable[tuple[str, Any]]) -> None:
        self.events += 1
        when = e.when
        if when is not None:
            if self.first is None or when < self.first:
                self.first = when
            if self.last is None or when > self.last:
                self.last = when
        for kind in kinds:
            self.kinds[kind] += 1
            if kind == (_SECURITY, 4688) and "CommandLine" in e.more:
                self.kinds[_WITH_WORDS] += 1
            elif kind == _SCRIPTS and e.level == "debug":              # those Windows finds odd are written down anyway, as warnings
                self.kinds[_ALL_SCRIPTS] += 1

    def join(self, other: "_Seen") -> None:
        self.kinds.update(other.kinds)
        self.events += other.events
        self.first = min((x for x in (self.first, other.first) if x), default=None)
        self.last = max((x for x in (self.last, other.last) if x), default=None)


def _system_of(source: _Source) -> str:
    """What system a rule is for, or "" if it could be any."""
    log, which = source.kinds[0]
    if log in ("any", "log"):
        return "linux" if which == "audit log" else "windows" if str(which).startswith("windows ") and which != "windows firewall" else "web" if which in _WEB_LOGS else ""
    return "linux" if log in ("linux", "audit", "linux-sysmon", "program") else "windows"


def _could(rule: SigmaRule, words: bool) -> bool:
    """Whether a rule for programs starting can go by Windows' own record of it, which says less than Sysmon's."""
    assert rule._source is not None
    return rule._whole.possible(lambda name: name.lower() not in _NOT_IN_4688 and (words or name.lower() != "commandline"), _Look(Event()), rule._source)


def _state(rule: SigmaRule, seen: "Mapping[tuple[str, Any], int]") -> str:
    if isinstance(rule, SigmaCorrelation):                             # it needs as many of its rules to work as have to fit
        states = sorted((_state(r, seen) for r in rule.of), key=("works", "waiting", "cannot").index)
        return states[rule.least - 1 if rule.kind.startswith("temporal") else 0]
    source = rule._source
    assert source is not None
    if source.kinds[-1] == (_SECURITY, 4688) and not any(k in seen for k in source.kinds[:-1]):
        if _could(rule, _WITH_WORDS in seen):
            return "works" if (_SECURITY, 4688) in seen else "cannot"
        return "cannot"
    if source.kinds[0] == _SCRIPTS and _ALL_SCRIPTS not in seen:
        return "waiting" if any((log, None) in seen for log, _ in source.kinds) else "cannot"
    there = [k for k in source.kinds if k in seen]
    if there:
        numbers = rule._whole.numbers() if there[0][1] is None and there[0][0] not in ("any", "linux") else None
        return "works" if numbers is None or any((log, int(n)) in seen for log, _ in there for n in numbers if n.isdecimal()) else "waiting"
    if source.kinds[0][0] in ("audit", "linux-sysmon"):
        return "waiting" if any((log, None) in seen for log, _ in source.kinds) and source.kinds[0] != ("audit", "started") else "cannot"
    return "waiting" if any((log, None) in seen for log, n in source.kinds if n is not None) and source.kinds[0] != _COMMANDS else "cannot"


def _policy(key: str, value: str, data: str = "1", kind: str = "REG_DWORD") -> tuple[str, str]:
    return f'reg add "HKLM\\SOFTWARE\\{key}" /v {value} /t {kind} /d {data} /f', f'reg delete "HKLM\\SOFTWARE\\{key}" /v {value} /f'


def _steps_on_windows(states: Sequence[tuple[SigmaRule, str]], seen: "Mapping[tuple[str, Any], int]") -> list[Step]:
    out = []
    cannot = [r for r, state in states if state == "cannot"]

    def wants(log: str, number: Any = None) -> list[SigmaRule]:
        return [r for r in cannot if any(k[0] == log and (number is None or k[1] == number) for k in r._source.kinds)]   # type: ignore[union-attr]
    if (_SECURITY, None) not in seen and (some := wants(_SECURITY)):
        n = sum((_SECURITY, 4688) not in r._source.kinds for r in some)   # type: ignore[union-attr]
        if n:
            out.append(Step("Read its Security log", n, "Windows keeps it from everybody but administrators. Gather or read the logs in a terminal that's run as administrator."))
    if (_SYSMON, None) not in seen and (some := wants(_SYSMON)):
        starts = len(wants(_SYSMON, 1))
        out.append(Step("Sysmon, Microsoft's own recorder of what programs do", len(some),
                        f"It's a part of Windows 11, since February 2026, and of Server 2025, that isn't turned on. As it comes, it records programs starting, with their command lines, which {starts:,} of these rules "
                        "want. The others are about files, the registry, names looked up and so on, and for those it needs a file of settings: sysmon -c FILE.xml. People publish such files. "
                        f"Command lines can have passwords in them. {_PLAIN} If you've installed Sysmon yourself before, take that out first, with sysmon -u.",
                        ["Enable-WindowsOptionalFeature -Online -FeatureName Sysmon", "sysmon -accepteula -i"], ["sysmon -u", "Disable-WindowsOptionalFeature -Online -FeatureName Sysmon"],
                        "https://learn.microsoft.com/windows/security/operating-system-security/sysmon/overview"))
    rest = [r for r, _ in states if r._source.kinds[0][0] == _SYSMON and (_SYSMON, 1) not in r._source.kinds]   # type: ignore[union-attr]
    if (_SYSMON, None) in seen and rest and not any((_SYSMON, n) in seen for n in (3, 7, 10, 11, 12, 13, 17, 22)):
        out.append(Step("More from Sysmon", len(rest), "It's there, but only says which programs start and end. For files, the registry, names looked up and so on it needs a file of settings, which "
                        "people publish. It has a great deal to say about some of them, so a file made for this is better than turning it all on.", ["sysmon -c FILE.xml"], ["sysmon -c --"],
                        "https://learn.microsoft.com/windows/security/operating-system-security/sysmon/overview"))
    if _WITH_WORDS not in seen and (_SYSMON, 1) not in seen:
        n = sum(_could(r, True) for r in wants(_SECURITY, 4688))
        if n:
            add, take = _policy(r"Microsoft\Windows\CurrentVersion\Policies\System\Audit", "ProcessCreationIncludeCmdLine_Enabled")
            only = (_SECURITY, 4688) in seen
            out.append(Step("Programs starting, in Windows' Security log", n, ("Programs are recorded as they start, but not what they're started with. " if only else
                            "Without Sysmon, this records much of the same, for these rules. It isn't needed beside it. ") + f"Command lines can have passwords in them. {_PLAIN}",
                            ([] if only else ['auditpol /set /subcategory:"{0CCE922B-69AE-11D9-BED3-505054503030}" /success:enable']) + [add],
                            ([] if only else ['auditpol /set /subcategory:"{0CCE922B-69AE-11D9-BED3-505054503030}" /success:disable']) + [take],
                            "https://learn.microsoft.com/windows-server/identity/ad-ds/manage/component-updates/command-line-process-auditing"))
    explained = "https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_logging_windows"
    if _ALL_SCRIPTS not in seen:
        n = sum(r._source.kinds[0] == _SCRIPTS for r, _ in states)     # type: ignore[union-attr]
        if n:
            add, take = _policy(r"Policies\Microsoft\Windows\PowerShell\ScriptBlockLogging", "EnableScriptBlockLogging")
            out.append(Step("PowerShell's scripts", n, "Windows writes down only the scripts it finds odd by itself. This records all that PowerShell is given, by you as by anybody else, and any "
                            f"password in it. {_PLAIN} It's for the PowerShell that Windows has: PowerShell 7 has a setting of its own, which is explained there too.", [add], [take], explained))
    if n := len(wants(_SCRIPTS[0], 4103)):
        add, take = _policy(r"Policies\Microsoft\Windows\PowerShell\ModuleLogging", "EnableModuleLogging")
        all_of, none_of = _policy(r"Policies\Microsoft\Windows\PowerShell\ModuleLogging\ModuleNames", '"*"', '"*"', "REG_SZ")
        out.append(Step("PowerShell's commands", n, f"Every command it runs, with what it's given and what comes of it. It's a great deal, and can have passwords in it. {_PLAIN}", [add, all_of],
                        [take, none_of], explained))
    for name, what in (("Microsoft-Windows-DNS-Client/Operational", "Names being looked up"), ("Microsoft-Windows-TaskScheduler/Operational", "What scheduled tasks do")):
        logs = next(x for x in _CHANNELS.values() if name in x)
        if not any((x.lower(), None) in seen for x in logs) and (n := len(wants(name.lower()))):
            out.append(Step(what, n, "A log that Windows has, and that's off." + (" It says which sites are visited." if "DNS" in name else ""), [f'wevtutil sl "{name}" /e:true'], [f'wevtutil sl "{name}" /e:false']))
    return out


def _steps_on_linux(states: Sequence[tuple[SigmaRule, str]], seen: "Mapping[tuple[str, Any], int]") -> list[Step]:
    if ("audit", "started") in seen or ("linux-sysmon", 1) in seen:
        return []
    n = sum(state == "cannot" and _system_of(r._source) == "linux" and r._source.kinds[0][0] in ("audit", "log") for r, state in states)   # type: ignore[arg-type, union-attr]
    if not n:
        return []
    there = ("log", "audit log") in seen
    rules = "/etc/audit/rules.d/50-hearthglyph.rules"
    return [Step("Programs starting, and changes in /etc, in the audit log", n, ("The audit log is there, but doesn't have the programs that start. " if there else
                 "It's written by auditd, which most systems have to be given: on Fedora and its like it's called audit, and dnf installs it. ")
                 + f"Command lines can have passwords in them. {_PLAIN} On a busy computer it's a great deal, and only root can read it, so run hearthglyph with sudo.",
                 ([] if there else ["sudo apt install auditd"]) + [f"printf '%s\\n' '-a always,exit -F arch=b64 -S execve,execveat -k programs' '-w /etc/ -p wa -k settings' | sudo tee {rules}",
                                                                 "sudo augenrules --load"], [f"sudo rm {rules}", "sudo augenrules --load"], "https://man7.org/linux/man-pages/man7/audit.rules.7.html")]


def _logs_of(seen: _Seen) -> tuple[set[Any], str]:
    """The logs a computer has, and what system it must be."""
    logs = {k[0] for k in seen.kinds} | {k[1] for k in seen.kinds if k[0] == "log"}
    return logs, "windows" if "windows" in logs else "mac" if "macos log" in logs else "linux" if logs & {"linux", "audit log", "linux-sysmon"} else ""


def _an_address(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def _coverage(computers: Mapping[str, _Seen], rules: Sequence[SigmaRule], reasons: Sequence[tuple[str, int]] = (), here: str = "") -> Coverage:
    """What came of :class:`_Seen`.

    :param reasons: why rules can't be read, as :attr:`~hearthglyph.bench.sigma.RuleFiles.reasons` has it
    :param here: the name of the computer that events without one are from
    """
    known: dict[str, _Seen] = {}
    for name, seen in computers.items():
        name = name or here
        same = next((x for x in known if x.lower() == name.lower()), name)
        if same not in known:
            known[same] = _Seen()
        known[same].join(seen)
    macs = [name for name, seen in known.items() if name and _logs_of(seen)[1] == "mac"]
    if len(macs) == 1 and "" in known and _logs_of(known[""])[1] == "mac":        # macOS's log doesn't name the computer it's from
        known[macs[0]].join(known.pop(""))
    out = []
    for name, seen in known.items():
        logs, system = _logs_of(seen)
        device = system == "linux" and _an_address(name) and not logs & {"systemd journal", "audit log", "linux-sysmon"}
        if device:
            system = ""
        web = bool(logs & set(_WEB_LOGS))
        kinds = seen.kinds
        for log in ("audit", "linux-sysmon"):
            if log == "audit" and ("log", "audit log") in kinds or any(k[0] == log for k in kinds):
                kinds[log, None] += 1
        states = [(r, _state(r, kinds)) for r in rules if device and r._source.kinds[0][0] in ("linux", "program") or (of := _system_of(r._source)) in ("", system) or of == "web" and web]   # type: ignore[arg-type, union-attr]
        by: dict[str, KindCoverage] = {}
        for rule, state in states:
            one = by.setdefault(rule.for_log, KindCoverage(rule.for_log))
            setattr(one, state, getattr(one, state) + 1)
        steps = _steps_on_windows(states, kinds) if system == "windows" else _steps_on_linux(states, kinds) if system == "linux" else []
        got = ComputerCoverage(name, system, seen.events, seen.first, seen.last, sorted(by.values(), key=lambda k: (-k.works, -k.waiting, -k.cannot, k.name)),
                               sorted(steps, key=lambda s: -s.gains))
        if system == "mac" and (n := sum(n for why, n in reasons if "here: macos" in why)):
            got.note = f"{n:,} {'more ' if got.rules else 'of the '}rules are for Macs, and can't be used: they want each program that starts, which macOS doesn't write in any log"
        if device:
            got.note = "It's only known by its address, so it's something that sends syslog, such as a router. What it records is up to its own settings."
        out.append(got)
    return Coverage(sorted(out, key=lambda c: (-c.events, c.name)))


def coverage_lines(c: ComputerCoverage) -> list[tuple[str, str]]:
    """A computer in words, as lines with what each is: ``title``, ``head``, ``good``, ``text``, ``muted``, ``link`` or ``command``."""
    out = [("title", c.summary)]
    if c.first and c.last:
        out.append(("muted", f"from {c.events:,} event{'s' * (c.events != 1)}, {c.first:%Y-%m-%d %H:%M} to {c.last:%Y-%m-%d %H:%M}"))
    if c.note:
        out.append(("text", c.note))
    if c.kinds:
        out += [("text", ""), ("head", f"{'can work':>9}  {'waiting':>7}  {'cannot':>6}  the rules for")]
        few = [k for k in c.kinds if not k.works and not k.waiting and k.cannot < 10]
        few = few if len(few) > 4 else []
        shown = [k for k in c.kinds if k not in few]
        shown += [KindCoverage(f"{len(few)} other kinds of event", cannot=sum(k.cannot for k in few))] if few else []
        out += [("good" if k.works else "text" if k.waiting else "muted", f"{k.works or '·':>9}  {k.waiting or '·':>7}  {k.cannot or '·':>6}  "
                 + k.name.removesuffix(f" on {_SYSTEMS[c.system]}")) for k in shown]
    if c.steps:
        out += [("text", ""), ("head", "What to turn on for more, if you want it. Nothing is turned on for you")]
        for n, s in enumerate(c.steps, 1):
            out += [("text", ""), ("title", f"{n}. {s.title}: {s.gains:,} rule{'s' * (s.gains != 1)}"), ("text", s.about)]
            if s.commands:
                out.append(("muted", "In a terminal" if c.system == "linux" else "In PowerShell, run as administrator"))
                out += [("command", x) for x in s.commands]
                out.append(("muted", "To undo it"))
                out += [("command", x) for x in s.undo]
            if s.explained:
                out.append(("link", "Explained at " + s.explained))
        if len(c.steps) > 1:
            out += [("text", ""), ("muted", "Some rules are counted under more than one of these.")]
    return out
