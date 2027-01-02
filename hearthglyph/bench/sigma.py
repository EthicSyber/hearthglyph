"""Sigma rules: detection rules in the open format that most published ones are written in, read and tried on events.

::

    # oven.yml
    title: Somebody tried many names
    status: experimental
    author: Ana Baker
    logsource:
        product: hearthglyph
    detection:
        tried:
            what: unknown-user
            address|cidr: 203.0.113.0/24
        usual:
            user|startswith: test
        condition: tried and not usual
    level: medium

::

    rules = read_rules(["rules/"])
    for rule in rules.rules:
        if rule.fits(event):
            print(rule.level, rule.title, [str(x) for x in rule.why(event)])

The format is written down at https://sigmahq.io. All of it that's about one event is read: selections, keywords, wildcards, conditions with ``1 of`` and ``all
of``, and every modifier but ``expand``, whose lists of names only you would have.

Rules over several events (Sigma calls them correlations) are read too: so many in so long, many different values, or one thing and then another. Each goes by
other rules, which say what the events are. This one finds somebody who got in after trying for a while::

    title: Somebody who got in after trying
    correlation:
        type: temporal_ordered
        rules: [many_tries, got_in]
        group-by: [address]
        timespan: 1h
    level: high
    ---
    title: Many tries
    name: many_tries
    correlation:
        type: event_count
        rules: [one_try]
        group-by: [address]
        timespan: 10m
        condition:
            gte: 10
    ---
    title: One try
    name: one_try
    logsource:
        product: hearthglyph
    detection:
        tried:
            what: sign-in-failed
        condition: tried
    ---
    title: Got in
    name: got_in
    logsource:
        product: hearthglyph
    detection:
        in:
            what: sign-in
        condition: in

The rules that such a rule goes by find nothing by themselves, as Sigma has it, unless it says ``generate: true``.

A rule says what kind of log it's for (``logsource``), and is only tried on that. It's read for Windows' event logs, those of Sysmon and PowerShell among them,
web servers, and Linux's system logs and audit log. ``product: hearthglyph`` is for rules of your own: it's any event, with the fields ``hearthglyph logs`` shows (``what``,
``user``, ``address``...), and ``service: oven`` with it keeps to the logs of that kind.

What can't be read is refused with a reason, and never guessed at. A rule can't do anything but read, and none can take for ever.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import math
import os
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from ..errors import HearthglyphException
from ..term.logs import parse_time
from ..term.patterns import Pattern, PatternError
from ..term.yamlfile import YamlError, parse_yaml_all
from .auditlog import AuditEvent, AuditRecord, _values, read_records
from .logs import COLUMNS, Event

__all__ = ["SigmaRule", "SigmaError", "Reason", "RuleFiles", "read_rules", "parse_rules", "RULE_LEVELS", "SigmaCorrelation", "CORRELATIONS"]


class SigmaError(HearthglyphException):
    """A rule can't be read, or needs something that isn't here."""


#: How serious what a rule finds is, least first.
RULE_LEVELS = ("informational", "low", "medium", "high", "critical")
_BIGGEST = 2_000_000                                                   # bytes of a file
_DEEPEST = 40


@dataclass(frozen=True)
class Reason:
    """One thing that made a rule fit an event: the ``field``, the ``value`` it had there, and the ``test`` it passed, in words. ``part`` is
    the name the rule has for it."""
    field: str
    value: str
    test: str
    part: str = ""

    def __str__(self) -> str:
        return f"{self.field} {self.test}" if self.field else f"it has {self.test}"

    def shown(self, width: int = 200) -> str:
        """It with the value, or the part of a long value that the test is about."""
        value = " ".join(self.value.split())
        if not self.field or not value:
            return str(self)
        if len(value) > width:
            m = re.search(r"contains (.+?)(?= and contains |$)", self.test)
            at = value.lower().find(" ".join(m[1].split()).lower()) if m else -1
            begin = max(0, at - width // 3)
            end = begin + width
            if self.test.startswith("ends with "):
                begin, end = len(value) - width, len(value)
            value = ("…" if begin else "") + value[begin:end] + ("…" if end < len(value) else "")
        return f"{self}: {value}"


# ----------------------------------------------------------- where fields are
_XML = {"Level": re.compile(r"<Level>([^<]*)<"), "Task": re.compile(r"<Task>([^<]*)<"), "Opcode": re.compile(r"<Opcode>([^<]*)<"), "Keywords": re.compile(r"<Keywords>([^<]*)<"),
        "Provider_Name": re.compile(r"<Provider [^>]*?\bName=[\"']([^\"']*)"), "UserID": re.compile(r"<Security [^>]*?\bUserID=[\"']([^\"']*)")}
_INTEGRITY = {"S-1-16-0": "Untrusted", "S-1-16-4096": "Low", "S-1-16-8192": "Medium", "S-1-16-8448": "Medium", "S-1-16-12288": "High", "S-1-16-16384": "System"}
_NOTHING: tuple[Any, ...] = ()


def _known(v: Any) -> tuple[Any, ...]:
    return tuple(v) if isinstance(v, (list, tuple)) else (v,) if v is not None else _NOTHING


class _Look:
    """An event as a rule sees it: its values by the names that rules have for them. What's been looked up is kept, as many rules ask the same."""

    def __init__(self, event: Event) -> None:
        self.event = event
        self.found: dict[Any, tuple[Any, ...]] = {}
        self.lowered: dict[Any, list[str]] = {}
        self._loose: dict[str, Any] | None = None

    def values(self, source: "_Source", name: str) -> tuple[Any, ...]:
        """What a field has: usually one value, none if the event doesn't say."""
        key = (source.names, name)
        got = self.found.get(key)
        if got is None:
            got = self.found[key] = tuple(x for v in source.names(self, name) for x in _known(v))
        return got

    def lower(self, source: "_Source", name: str) -> list[str]:
        """The same, as text in lower case."""
        return self.lower_by(source.names, name)

    def lower_by(self, names: "_Names", name: str) -> list[str]:
        """The same, with what finds the fields."""
        got = self.lowered.get((names, name))
        if got is None:
            got = self.lowered[names, name] = [_text(x).lower() for v in names(self, name) for x in _known(v)]
        return got

    def more(self, name: str) -> tuple[Any, ...]:
        """A field by the log's own name for it. Capitals and spaces only matter if two would be the same without."""
        more = self.event.more
        if name in more:
            return (more[name],)
        if self._loose is None:
            self._loose = {}
            for k, v in more.items():
                self._loose.setdefault(k.replace(" ", "").lower(), v)
        got = self._loose.get(name.replace(" ", "").lower())
        if got is None and "." in name:                                # one thing inside another, in JSON
            got = more
            for part in name.split("."):
                got = got.get(part) if isinstance(got, Mapping) else None
        return (got,) if got is not None else _NOTHING


def _windows(look: _Look, name: str) -> tuple[Any, ...]:
    e = look.event
    if name in e.more and name not in ("event", "record"):
        return (e.more[name],)
    if name == "EventID":
        return look.more("event")
    if name in ("Channel", "EventLog"):
        return (e.log.removeprefix("Windows "),)
    if name in ("Computer", "ComputerName", "Hostname"):
        return (e.host,) if e.host else _NOTHING
    if name in _XML:
        m = _XML[name].search(e.raw)
        if m is None and name == "Provider_Name" and e.program:        # Event.program is without the first part of it
            return (e.program, "Microsoft-Windows-" + e.program)
        return (m[1],) if m and m[1] else _NOTHING
    if name == "EventRecordID":
        return look.more("record")
    if name == "Data":                                                 # what an event has without a name for it
        return tuple(v for k, v in e.more.items() if re.fullmatch(r"data\d+", k))
    if name == "Execution_ProcessID":
        return (e.pid,) if e.pid else _NOTHING
    return look.more(name)


_4688 = {"Image": "NewProcessName", "ParentImage": "ParentProcessName", "User": "SubjectUserName", "ProcessId": "NewProcessId", "ParentProcessId": "ProcessId",
         "LogonId": "SubjectLogonId"}


def _program_start(look: _Look, name: str) -> tuple[Any, ...]:
    """A program starting: Sysmon's event 1, or 4688 of Windows' own Security log, which has other names for the same."""
    if look.event.more.get("event") == 4688:
        if name == "IntegrityLevel":
            return tuple(_INTEGRITY.get(str(v), v) for v in look.more("MandatoryLabel"))
        name = _4688.get(name, name)
    return _windows(look, name)


def _antivirus(look: _Look, name: str) -> tuple[Any, ...]:
    return _windows(look, {"Signature": "Threat Name", "Filename": "Path"}.get(name, name))


_WEB = {"cs-method": ("cs-method", "method"), "c-method": ("cs-method", "method"), "sc-status": ("sc-status", "status"), "cs-user-agent": ("cs(User-Agent)", "agent"),
        "c-useragent": ("cs(User-Agent)", "agent"), "cs-referer": ("cs(Referer)", "referrer"), "cs-referrer": ("cs(Referer)", "referrer"), "cs-host": ("cs-host", "host"),
        "cs-cookie": ("cs(Cookie)",), "sc-bytes": ("sc-bytes", "bytes")}


def _web(look: _Look, name: str) -> tuple[Any, ...]:
    e = look.event
    if name in _WEB:
        return next((got for x in _WEB[name] if (got := look.more(x))), _NOTHING)
    if name == "c-ip":
        return (e.address,) if e.address else _NOTHING
    if name == "cs-username":
        return (e.user,) if e.user else _NOTHING
    if name in ("cs-uri", "c-uri", "cs-uri-query", "cs-uri-stem"):
        stem, query = look.more("cs-uri-stem"), look.more("cs-uri-query")
        if stem:
            whole = str(stem[0]) + (f"?{query[0]}" if query and query[0] not in ("", "-") else "")
        else:
            path = look.more("path")
            if not path:
                return _NOTHING
            whole = str(path[0])
        if name == "cs-uri-stem":
            return (whole.partition("?")[0],)
        # rules look in cs-uri-query for what's in the path too, as most web servers write them as one
        return (whole.partition("?")[2], whole) if name == "cs-uri-query" and "?" in whole else (whole,)
    return look.more(name)


def _usual(look: _Look, name: str) -> tuple[Any, ...]:
    """The fields that ``hearthglyph logs`` shows, and the log's own."""
    e = look.event
    if name in COLUMNS and name not in e.more:
        v = getattr(e, "when" if name == "time" else name)
        return (v,) if v not in ("", 0, None) else _NOTHING
    return look.more(name)


def _linux(look: _Look, name: str) -> tuple[Any, ...]:
    return look.more(name) or _usual(look, name)


def _records(look: _Look) -> "list[AuditRecord]":
    got = look.found.get("records")
    if got is None:
        got = look.found["records"] = tuple(read_records(look.event.raw))
    return list(got)


def _audit(look: _Look, name: str) -> tuple[Any, ...]:
    """Linux's audit log, by its own names for things."""
    return _values(_records(look), name) or _usual(look, name)


_STARTED = {"Image": "file", "CommandLine": "command", "ParentImage": "parent", "ParentCommandLine": "parent command", "CurrentDirectory": "folder", "ParentProcessId": "ppid"}


def _on_linux(look: _Look, name: str) -> tuple[Any, ...]:
    """What programs do on Linux, by the names that rules have for it: from Sysmon for Linux, or the audit log, which has others for the same."""
    e = look.event
    if e.log != "audit log":
        return _windows(look, name)
    if name in _STARTED:
        return look.more(_STARTED[name])
    if name == "User":
        who = AuditEvent(_records(look)).user("uid")
        return (who,) if who else _NOTHING
    if name == "ProcessId":
        return (e.pid,) if e.pid else _NOTHING
    if name == "TargetFilename":
        return look.more("made")
    if name in ("DestinationIp", "DestinationPort"):
        return (e.address if name == "DestinationIp" else e.port,)
    if name == "Initiated":
        return ("true",)
    return _NOTHING


_Names = Callable[[_Look, str], "tuple[Any, ...]"]


@dataclass(frozen=True)
class _Source:
    """The events a rule is for. ``kinds`` are what :func:`_kinds` says of an event, any of which will do, ``names`` finds its fields, ``only``
    are fields it has to have on top, and ``words`` say what it is."""
    kinds: tuple[tuple[str, Any], ...]
    names: _Names
    words: str
    only: tuple[tuple[str, str], ...] = ()


_MW = "Microsoft-Windows-"
_CHANNELS: dict[str, tuple[str, ...]] = {
    "security": ("Security",), "system": ("System",), "application": ("Application",), "sysmon": (_MW + "Sysmon/Operational",),
    "powershell": (_MW + "PowerShell/Operational", "PowerShellCore/Operational"), "powershell-classic": ("Windows PowerShell",),
    "windefend": (_MW + "Windows Defender/Operational",), "taskscheduler": (_MW + "TaskScheduler/Operational",), "ntlm": (_MW + "NTLM/Operational",),
    "wmi": (_MW + "WMI-Activity/Operational",), "dns-server": ("DNS Server",), "dns-server-analytic": (_MW + "DNS-Server/Analytical",),
    "dns-client": (_MW + "DNS Client Events/Operational", _MW + "DNS-Client/Operational"), "dhcp": (_MW + "DHCP-Server/Operational",),
    "driver-framework": (_MW + "DriverFrameworks-UserMode/Operational",), "msexchange-management": ("MSExchange Management",),
    "printservice-admin": (_MW + "PrintService/Admin",), "printservice-operational": (_MW + "PrintService/Operational",),
    "codeintegrity-operational": (_MW + "CodeIntegrity/Operational",), "firewall-as": (_MW + "Windows Firewall With Advanced Security/Firewall",),
    "bits-client": (_MW + "Bits-Client/Operational",), "applocker": tuple(_MW + "AppLocker/" + x for x in ("EXE and DLL", "MSI and Script", "Packaged app-Deployment", "Packaged app-Execution")),
    "security-mitigations": tuple(_MW + "Security-Mitigations/" + x for x in ("KernelMode", "UserMode", "Kernel Mode", "User Mode")), "smbclient-security": (_MW + "SmbClient/Security",),
    "smbclient-connectivity": (_MW + "SmbClient/Connectivity",), "smbserver-connectivity": (_MW + "SMBServer/Connectivity",), "ldap": (_MW + "LDAP-Client/Debug",),
    "appxdeployment-server": (_MW + "AppXDeploymentServer/Operational",), "appxpackaging-om": (_MW + "AppxPackaging/Operational",), "lsa-server": (_MW + "LSA/Operational",),
    "openssh": ("OpenSSH/Operational",), "terminalservices-localsessionmanager": (_MW + "TerminalServices-LocalSessionManager/Operational",),
    "shell-core": (_MW + "Shell-Core/Operational",), "capi2": (_MW + "CAPI2/Operational",), "diagnosis-scripted": (_MW + "Diagnosis-Scripted/Operational",),
    "certificateservicesclient-lifecycle-system": (_MW + "CertificateServicesClient-Lifecycle-System/Operational",), "iis-configuration": ("Microsoft-IIS-Configuration/Operational",),
    "appmodel-runtime": (_MW + "AppModel-Runtime/Admin",), "bitlocker": (_MW + "BitLocker/BitLocker Management",), "vhdmp": (_MW + "VHDMP/Operational",),
    "microsoft-servicebus-client": ("Microsoft-ServiceBus-Client/Admin", "Microsoft-ServiceBus-Client/Operational"),
    "servicebus-client": ("Microsoft-ServiceBus-Client/Admin", "Microsoft-ServiceBus-Client/Operational"), "ntfs": (_MW + "Ntfs/Operational",),
    "kernel-shimengine": (_MW + "Kernel-ShimEngine/Operational", _MW + "Kernel-ShimEngine/Diagnostic"), "sense": (_MW + "SENSE/Operational",),
    "application-experience": (_MW + "Application-Experience/Program-Telemetry", _MW + "Application-Experience/Program-Compatibility-Assistant"),
}
# what happened -> the log that says so, the numbers of its events, and how to say it
_CATEGORIES: dict[str, tuple[str, tuple[int, ...], str]] = {
    "process_creation": ("sysmon", (1,), "programs starting"), "file_change": ("sysmon", (2,), "files whose times are changed"), "network_connection": ("sysmon", (3,), "programs' connections"),
    "sysmon_status": ("sysmon", (4, 16), "Sysmon starting, stopping and being set up"), "process_termination": ("sysmon", (5,), "programs ending"), "driver_load": ("sysmon", (6,), "drivers being loaded"),
    "image_load": ("sysmon", (7,), "programs loading libraries"), "create_remote_thread": ("sysmon", (8,), "programs starting threads in others"),
    "raw_access_thread": ("sysmon", (9,), "disks being read directly"), "process_access": ("sysmon", (10,), "programs opening others"), "file_event": ("sysmon", (11,), "files being made"),
    "registry_event": ("sysmon", (12, 13, 14), "the registry"), "registry_add": ("sysmon", (12,), "new registry keys"), "registry_delete": ("sysmon", (12,), "registry keys being deleted"),
    "registry_set": ("sysmon", (13,), "registry values being set"), "registry_rename": ("sysmon", (14,), "registry keys being renamed"),
    "create_stream_hash": ("sysmon", (15,), "hidden parts of files"), "pipe_created": ("sysmon", (17, 18), "named pipes"), "wmi_event": ("sysmon", (19, 20, 21), "WMI being told to act by itself"),
    "dns_query": ("sysmon", (22,), "names being looked up"), "file_delete": ("sysmon", (23, 26), "files being deleted"), "file_delete_detected": ("sysmon", (26,), "files being deleted"),
    "clipboard_change": ("sysmon", (24,), "the clipboard"), "process_tampering": ("sysmon", (25,), "programs changed as they run"),
    "file_block_executable": ("sysmon", (27,), "programs Sysmon kept from being saved"), "file_block_shredding": ("sysmon", (28,), "files Sysmon kept from being wiped"),
    "file_executable_detected": ("sysmon", (29,), "programs being saved"), "sysmon_error": ("sysmon", (255,), "Sysmon's errors"),
    "ps_module": ("powershell", (4103,), "PowerShell's commands"), "ps_script": ("powershell", (4104,), "PowerShell's scripts"),
    "ps_classic_start": ("powershell-classic", (400,), "PowerShell starting"), "ps_classic_provider_start": ("powershell-classic", (600,), "PowerShell's providers starting"),
}
_REGISTRY_ONLY = {"registry_add": (("EventType", "CreateKey"),), "registry_delete": (("EventType", "Delete"),)}
_DEFENDER_FOUND = (1006, 1007, 1008, 1009, 1010, 1011, 1012, 1015, 1017, 1018, 1019, 1115, 1116, 1117)
_LINUX_PROGRAMS = {"sshd": ("sshd", "sshd-session"), "sudo": ("sudo",), "cron": ("cron", "crond", "crontab"), "clamav": ("clamd", "clamav", "freshclam", "clamscan"),
                   "vsftpd": ("vsftpd",), "guacamole": ("guacd", "guacamole")}
# what Sysmon for Linux writes, and which of it the audit log can have too
_ON_LINUX = ("process_creation", "network_connection", "sysmon_status", "process_termination", "raw_access_thread", "file_event", "file_delete")
_IN_AUDIT = {"process_creation": "started", "file_event": "made", "network_connection": "connected"}
_WEB_LOGS = ("web server", "iis", "nginx errors", "apache errors")


def _kinds(e: Event) -> Iterable[tuple[str, Any]]:
    """What kinds of event this is, as :class:`_Source` names them."""
    log = e.log.lower()
    yield "any", None
    yield "log", log
    if log.startswith("windows ") and log != "windows firewall":
        yield "windows", None
        yield log[8:], None
        yield log[8:], e.more.get("event")
    elif log in ("system log", "systemd journal"):
        yield "linux", None
        yield "program", e.program.lower()
    elif log == "audit log":
        what = "started" if e.what == "program-started" else next((x for x in ("made", "connected") if x in e.more), "")
        if what:
            yield "audit", what
    elif log == "sysmon for linux":
        yield "linux-sysmon", e.more.get("event")


def _source(logsource: Mapping[str, Any]) -> _Source:
    """What events a rule's ``logsource`` means.

    :raises SigmaError: none that are read here
    """
    product, category, service = (str(logsource.get(k) or "").strip().lower() for k in ("product", "category", "service"))
    named = " ".join(x for x in (product, category, service) if x)
    if not named:
        raise SigmaError("it doesn't say what kind of log it's for (logsource)")
    if product == "hearthglyph":
        if category:
            raise SigmaError("with product: hearthglyph there's only service, for one kind of log: say what happened in the detection, as what: sign-in-failed")
        short = service.removeprefix("windows ").removeprefix(_MW.lower()).partition("/")[0]
        words = f"the {short} log on Windows" if service.startswith("windows ") and service != "windows firewall" else f"{service} logs" if service else "events of any kind"
        return _Source((("log", service),) if service else (("any", None),), _usual, words)
    if product == "windows" or not product and category == "antivirus":
        if category == "antivirus":
            return _Source(tuple((_CHANNELS["windefend"][0].lower(), n) for n in _DEFENDER_FOUND), _antivirus, "Defender finding harmful software")
        if category in _CATEGORIES:
            log, numbers, words = _CATEGORIES[category]
            kinds: tuple[tuple[str, Any], ...] = tuple((c.lower(), n) for c in _CHANNELS[log] for n in numbers)
            if category == "process_creation":
                return _Source((*kinds, ("security", 4688)), _program_start, "programs starting on Windows")
            return _Source(kinds, _windows, words + " on Windows", _REGISTRY_ONLY.get(category, ()))
        if not category and service in _CHANNELS:
            log = _CHANNELS[service][0].removeprefix(_MW).partition("/")[0]
            return _Source(tuple((c.lower(), None) for c in _CHANNELS[service]), _windows, f"the {log} log" + ("" if "Windows" in log else " on Windows"))
        if not category and not service:
            return _Source((("windows", None),), _windows, "any Windows event")
    elif not product and (category == "webserver" and not service or not category and service in ("apache", "nginx")) or product in ("apache", "nginx") and category in ("", "webserver"):
        which = service or product
        logs = {"apache": ("web server", "apache errors"), "nginx": ("web server", "nginx errors")}.get(which, _WEB_LOGS)
        return _Source(tuple(("log", x) for x in logs), _web, "web servers' logs")
    elif product == "linux" and category in _ON_LINUX and service in ("", "sysmon"):
        in_audit = (("audit", _IN_AUDIT[category]),) if category in _IN_AUDIT and not service else ()
        return _Source((*in_audit, *(("linux-sysmon", n) for n in _CATEGORIES[category][1])), _on_linux, _CATEGORIES[category][2] + " on Linux")
    elif product == "linux" and service == "auditd" and not category:
        return _Source((("log", "audit log"),), _audit, "Linux's audit log")
    elif product == "linux" and not category:
        if service in ("", "syslog", "auth"):
            return _Source((("linux", None),), _linux, "Linux's system logs")
        if service in _LINUX_PROGRAMS:
            return _Source(tuple(("program", x) for x in _LINUX_PROGRAMS[service]), _linux, f"what {service} logs")
    raise SigmaError(f"it's for a kind of log that isn't read here: {named}")


# --------------------------------------------------------------------- values
_STAR, _ONE, _DASH = object(), object(), object()                      # any letters, any one letter, any kind of dash
_DASHES = "-/\u2013\u2014\u2015"


def _text(v: Any) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False, default=str)
    return "" if v is None else str(v)


def _shape(text: str) -> list[Any]:
    """A value's text as pieces: letters as they are, and wildcards."""
    out: list[Any] = []
    said = ""
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\" and text[i + 1:i + 2] in ("\\", "*", "?"):
            said += text[i + 1]
            i += 2
            continue
        if c in "*?":
            out += [said, _STAR if c == "*" else _ONE]
            said = ""
        else:
            said += c
        i += 1
    return [x for x in (*out, said) if x != ""]


def _dashed(shape: list[Any]) -> list[Any]:
    """With each dash or slash that begins a word standing for any of them, as Windows' programs take -e, /e and the long dashes."""
    out: list[Any] = []
    for x in shape:
        if not isinstance(x, str):
            out.append(x)
            continue
        at = 0
        for m in re.finditer(rf"(?<!\w)[{_DASHES}](?=\w)", x):
            out += [x[at:m.start()], _DASH]
            at = m.end()
        out.append(x[at:])
    return [x for x in out if x != ""]


def _wild(shape: Sequence[Any], cased: bool) -> Callable[[str], bool]:
    """What says whether a whole text is of that shape. The text is in lower case already unless it's ``cased``."""
    parts: list[Any] = [[]]                                            # between the stars
    for x in shape:
        if x is _STAR:
            parts.append([])
        else:
            parts[-1].append(x if not isinstance(x, str) or cased else x.lower())
    if all(isinstance(x, str) for p in parts for x in p):
        words = ["".join(p) for p in parts]
        first, last = words[0], words[-1]
        if len(words) == 1:
            return lambda s: s == first
        middle = [w for w in words[1:-1] if w]
        if not middle:
            if not first:
                return lambda s: s.endswith(last)
            if not last:
                return lambda s: s.startswith(first)
            both = len(first) + len(last)
            return lambda s: len(s) >= both and s.startswith(first) and s.endswith(last)
        if not first and not last and len(middle) == 1:
            one = middle[0]
            return lambda s: one in s

    def pattern(p: list[Any]) -> "re.Pattern[str]":                    # as long as what it fits, so it can't be slow
        return re.compile("".join(re.escape(x) if isinstance(x, str) else "." if x is _ONE else f"[{re.escape(_DASHES)}]" for x in p), re.DOTALL)
    sizes = [sum(len(x) if isinstance(x, str) else 1 for x in p) for p in parts]
    looks = [pattern(p) for p in parts]

    def fits(s: str) -> bool:
        if len(parts) == 1:
            return looks[0].fullmatch(s) is not None
        if not looks[0].match(s):
            return False
        at, end = sizes[0], len(s) - sizes[-1]
        for look in looks[1:-1]:
            m = look.search(s, at)
            if m is None:
                return False
            at = m.end()
        return at <= end and looks[-1].match(s, end) is not None
    return fits


def _said(shape: Sequence[Any]) -> str:
    """A shape as it's written."""
    return "".join(x if isinstance(x, str) else "*" if x is _STAR else "?" if x is _ONE else "-" for x in shape)


def _in_words(shape: Sequence[Any]) -> str:
    if shape == [_STAR]:
        return "is there"
    inner = shape[1:] if shape and shape[0] is _STAR else shape
    before, inner = len(inner) != len(shape), list(inner)
    after = bool(inner) and inner[-1] is _STAR
    inner = inner[:-1] if after else inner
    if any(x is _STAR or x is _ONE for x in inner):
        return f"is like {_said(shape)}"
    return ("contains " if before and after else "ends with " if before else "begins with " if after else "is ") + (_said(inner) or "nothing")


_Fits = Callable[[_Look, _Source], bool]
_ENCODINGS = {"wide": "utf-16-le", "utf16le": "utf-16-le", "utf16be": "utf-16-be", "utf16": "utf-16"}
_COMPARE: dict[str, tuple[Callable[[float, float], bool], str]] = {"lt": (lambda a, b: a < b, "is less than"), "lte": (lambda a, b: a <= b, "is at most"),
                                                                 "gt": (lambda a, b: a > b, "is more than"), "gte": (lambda a, b: a >= b, "is at least")}
_CLOCK: dict[str, Callable[[Any], int]] = {"minute": lambda t: t.minute, "hour": lambda t: t.hour, "day": lambda t: t.day, "week": lambda t: t.isocalendar()[1],
                                         "month": lambda t: t.month, "year": lambda t: t.year}
_MODIFIERS = {"all", "cased", "neq", "exists", "contains", "startswith", "endswith", "windash", "base64", "base64offset", "re", "i", "m", "s", "cidr", "fieldref", "expand",
              *_ENCODINGS, *_COMPARE, *_CLOCK}


def _number(v: Any) -> "float | None":
    try:
        n = float(v) if not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None
    return n if n is not None and n == n else None


def _nothing_there(values: Iterable[Any]) -> bool:
    return all(v is None or v in ("", "-") for v in values)            # Windows writes - for what it doesn't know


def _offsets(data: bytes) -> list[str]:
    """What some bytes are in base64, wherever in a longer text they begin: the letters that are the same whatever is around them."""
    out = []
    for n in range(3):
        code = base64.b64encode(b"\0" * n + data).decode("ascii")
        out.append(code[(0, 2, 3)[n]:(None, -3, -2)[(len(data) + n) % 3]])
    return out


@dataclass(frozen=True)
class _Test:
    """A field and one value it's tried against."""
    name: str
    fits: _Fits
    words: str
    tail: "str | None" = None                                          # what comes after the last \ of any text that fits, if that's always the same
    plain: "tuple[str, str] | None" = None                             # how it's tried, for one that's only is, begins, ends or contains, and the word


def _tests(name: str, modifiers: Sequence[str], value: Any) -> list[_Test]:
    """One value of a rule as tests, any of which will do."""
    mods = set(modifiers)

    def test(fits: Callable[[Any], bool], words: str) -> _Test:        # on each value as it is
        return _Test(name, lambda look, source: any(fits(v) for v in look.values(source, name)), words)
    if "exists" in mods:
        there = value if isinstance(value, bool) else str(value).lower() in ("true", "yes")
        return [_Test(name, lambda look, source: (not _nothing_there(look.values(source, name))) == there, "is there" if there else "isn't there")]
    if "fieldref" in mods:
        other = str(value)
        how = next((m for m in ("contains", "startswith", "endswith") if m in mods), "")
        same: Callable[[str, str], bool] = {"contains": lambda a, b: b in a, "startswith": str.startswith, "endswith": str.endswith}.get(how, lambda a, b: a == b)

        def fits(look: _Look, source: _Source) -> bool:
            others = [x for x in look.lower(source, other) if x]
            return any(same(a, b) for a in look.lower(source, name) for b in others)
        return [_Test(name, fits, {"contains": "contains", "startswith": "begins with", "endswith": "ends with"}.get(how, "is the same as") + f" what {other} is")]
    if value is None:
        if mods - {"all", "neq", "cased"}:
            raise SigmaError(f"{name} has nothing to compare with")
        return [_Test(name, lambda look, source: _nothing_there(look.values(source, name)), "isn't there")]
    clock = next((m for m in modifiers if m in _CLOCK), "")
    order = next((m for m in modifiers if m in _COMPARE), "")
    if clock or order:
        want = _number(value)
        if want is None:
            raise SigmaError(f"{name} is compared with {_text(value)[:40]}, which isn't a number")
        fine, words = _COMPARE.get(order, (lambda a, b: a == b, "is"))
        if clock:
            part = _CLOCK[clock]

            def at(look: _Look, source: _Source) -> bool:
                times = [v if hasattr(v, "hour") else parse_time(_text(v)) for v in look.values(source, name)]
                if not times and name.lower() in ("timecreated", "timestamp", "time", "utctime", "@timestamp"):
                    times = [look.event.when]
                return any(t is not None and fine(part(t), want) for t in times)
            return [_Test(name, at, f"has {'an' if clock == 'hour' else 'a'} {clock} that {words} {_text(value)}")]
        return [test(lambda v: (n := _number(v)) is not None and fine(n, want), f"{words} {_text(value)}")]
    text = _text(value)
    if "re" in mods:
        try:
            pattern = Pattern(text, "i" in mods, "m" in mods, "s" in mods)
        except PatternError as e:
            raise SigmaError(e.message) from None
        return [test(lambda v: pattern.search(_text(v)), f"fits the pattern {text}")]
    if "cidr" in mods:
        try:
            net = ipaddress.ip_network(text.strip(), strict=False)
        except ValueError:
            raise SigmaError(f"{text[:60]} isn't a network") from None

        def inside(v: Any) -> bool:
            try:
                ip = ipaddress.ip_address(_text(v).strip().strip("[]").partition("%")[0])
            except ValueError:
                return False
            mapped = getattr(ip, "ipv4_mapped", None)
            return ip in net or mapped is not None and mapped in net
        return [test(inside, f"is in {net}")]
    if text == "" and not mods & {"contains", "startswith", "endswith"}:
        return [_Test(name, lambda look, source: _nothing_there(look.values(source, name)), "is empty")]
    shapes, told = [_shape(text)], ""
    cased = "cased" in mods
    encoded: "bytes | None" = None
    for m in modifiers:
        if m in ("base64", "base64offset", *_ENCODINGS):
            if encoded is None:
                if any(not isinstance(x, str) for x in shapes[0]):
                    raise SigmaError(f"{m} can't be done to a value with * or ? in it")
                encoded = "".join(shapes[0]).encode("utf-8")
                told = f" ({text})"
            if m in _ENCODINGS:
                encoded = encoded.decode("utf-8").encode(_ENCODINGS[m]) if m != "utf16" else b"\xff\xfe" + encoded.decode("utf-8").encode("utf-16-le")
            elif m == "base64":
                shapes, encoded = [[base64.b64encode(encoded).decode("ascii")]], b""
            else:
                shapes, encoded = [[x] for x in _offsets(encoded)], b""
            cased = cased or m.startswith("base64")
        elif m == "windash":
            shapes = [_dashed(x) for x in shapes]
        elif m == "contains":
            shapes = [_starred(x, True, True) for x in shapes]
        elif m == "startswith":
            shapes = [_starred(x, False, True) for x in shapes]
        elif m == "endswith":
            shapes = [_starred(x, True, False) for x in shapes]
    if encoded:
        raise SigmaError(f"{'|'.join(modifiers)} needs base64 after it")
    if shapes[0] and all(x is _STAR for x in shapes[0]):
        return [_Test(name, lambda look, source: not _nothing_there(look.values(source, name)), "is there")]
    out = []
    tail = _tail(shapes[0]) if len(shapes) == 1 and not cased and text != "-" else None
    for shape in shapes:
        good = _wild(shape, cased)
        words = _in_words(shape) + told
        if cased:
            out.append(test(lambda v, good=good: good(_text(v)), words))   # type: ignore[misc]
        else:
            out.append(_Test(name, lambda look, source, good=good: any(map(good, look.lower(source, name))), words, tail, _simple(shape)))   # type: ignore[misc]
    if text == "-":
        out.append(_Test(name, lambda look, source: _nothing_there(look.values(source, name)), "isn't there"))
    return out


def _simple(shape: Sequence[Any]) -> "tuple[str, str] | None":
    """How to try a shape that's one word, perhaps with anything before or after it."""
    words = [x for x in shape if isinstance(x, str)]
    if len(words) != 1 or any(x is _ONE or x is _DASH for x in shape):
        return None
    return {(False, False): "is", (True, False): "ends", (False, True): "begins", (True, True): "contains"}[shape[0] is _STAR, shape[-1] is _STAR], words[0].lower()


def _tail(shape: Sequence[Any]) -> "str | None":
    """What comes after the last backslash of a text of this shape, if that's always the same: most rules want a program by its file's name."""
    last = shape[-1] if shape else None
    if not isinstance(last, str) or "\\" not in last and len(shape) > 1:
        return None
    return last.lower().rpartition("\\")[2]


def _starred(shape: list[Any], before: bool, after: bool) -> list[Any]:
    out = [_STAR] if before and (not shape or shape[0] is not _STAR) else []
    out += shape
    if after and (not out or out[-1] is not _STAR or not shape):
        out.append(_STAR)
    return out


# ----------------------------------------------------------- parts of a rule
class _Node:
    """A part of a rule: whether it fits, why, and in words."""

    def fits(self, look: _Look, source: _Source) -> bool:
        raise NotImplementedError

    def why(self, look: _Look, source: _Source) -> list[Reason]:
        """What made it fit. It's only asked for what does."""
        return []

    def words(self) -> str:
        return ""

    def tails(self) -> "set[tuple[str, str]] | None":
        """Fields, and what comes after the last backslash in them: an event that has none of these can't fit. None if it can't be said."""
        return None

    def possible(self, has: Callable[[str], bool], nothing: _Look, source: _Source) -> bool:
        """Whether it could fit an event that only has some fields. ``nothing`` is one with none."""
        return True

    def numbers(self) -> "frozenset[str] | None":
        """The numbers of the Windows events that can fit, or None if they could be any."""
        return None


def _fewest(some: "Sequence[set[tuple[str, str]] | None]") -> "set[tuple[str, str]] | None":
    return min((x for x in some if x is not None), key=len, default=None)


def _together(some: "Sequence[set[tuple[str, str]] | None]") -> "set[tuple[str, str]] | None":
    return None if any(x is None for x in some) else set().union(*some)   # type: ignore[arg-type]


class _Field(_Node):
    """A field and its values: any will do, or all of them are needed."""

    def __init__(self, tests: list[list[_Test]], every: bool, turned: bool) -> None:
        self.tests, self.every, self.turned = tests, every, turned
        self.flat = [t for some in tests for t in some]
        self.name = self.flat[0].name
        # most tests are plain words, and one rule can have hundreds: those are tried together
        plain = [t.plain for t in self.flat if t.plain is not None]
        how = {k: tuple(w for h, w in plain if h == k) for k in ("is", "begins", "ends", "contains")}
        self.exact, self.begins, self.ends, self.contains = frozenset(how["is"]), how["begins"], how["ends"], how["contains"]
        self.rest = [t for t in self.flat if t.plain is None]
        self.all_words = [t.plain[1] for t in self.flat if t.plain] if every and all(t.plain and t.plain[0] == "contains" for t in self.flat) and len(self.flat) == len(tests) else None

    def tails(self) -> "set[tuple[str, str]] | None":
        if self.turned:
            return None
        some = [{(t.name, t.tail) for t in x} if all(t.tail is not None for t in x) else None for x in self.tests]
        return _fewest(some) if self.every else _together(some)        # type: ignore[arg-type]

    def possible(self, has: Callable[[str], bool], nothing: _Look, source: _Source) -> bool:
        return has(self.name) or self.fits(nothing, source)

    def numbers(self) -> "frozenset[str] | None":
        return self.exact if self.name == "EventID" and not self.turned and not self.every and len(self.exact) == len(self.tests) else None

    def _any(self, look: _Look, source: _Source) -> bool:
        if self.every and self.all_words is None:
            return all(any(t.fits(look, source) for t in some) for some in self.tests)
        values = look.lowered.get((source.names, self.name))
        if values is None:
            values = look.lower(source, self.name)
        if self.all_words is not None:
            if len(values) == 1:
                s = values[0]
                for word in self.all_words:
                    if word not in s:
                        return False
                return True
            return all(any(word in s for s in values) for word in self.all_words)
        for s in values:
            if s in self.exact or s.endswith(self.ends) or s.startswith(self.begins):
                return True
            for word in self.contains:
                if word in s:
                    return True
        for t in self.rest:
            if t.fits(look, source):
                return True
        return False

    def fits(self, look: _Look, source: _Source) -> bool:
        return self._any(look, source) != self.turned

    def why(self, look: _Look, source: _Source) -> list[Reason]:
        name = self.flat[0].name
        value = "\n".join(_text(v) for v in look.values(source, name))
        if self.turned:
            return [Reason(name, value, self.words().partition(" ")[2])]
        good = [t.words for some in self.tests for t in [next((t for t in some if t.fits(look, source)), None)] if t is not None]
        return [Reason(name, value, " and ".join(good if self.every else good[:1]))]

    def words(self) -> str:
        shown = [some[0].words for some in self.tests]
        first = shown[0].rpartition(" ")[0] if len(shown) > 1 else ""
        said = (" and " if self.every else " or ").join(shown[:12]) + (f", or {len(shown) - 12} more" if len(shown) > 12 else "")
        for begin in ("is like ", "contains ", "ends with ", "begins with ", "fits the pattern ", "is in ", "is ") if first else ():
            if all(x.startswith(begin) for x in shown) and not (begin == "is " and any(x == "is there" for x in shown)):
                said = begin + ("all of " if self.every else "") + ", ".join(x[len(begin):] for x in shown[:12]) + (f" and {len(shown) - 12} more" if len(shown) > 12 else "")
                if not self.every:
                    said = said.replace(begin, begin + "any of ", 1)
                break
        return f"{self.flat[0].name} {'not: ' if self.turned else ''}{said}"


class _Keywords(_Node):
    """Words that are looked for anywhere in an event."""

    def __init__(self, tests: list[tuple[Callable[[str], bool], str]], every: bool) -> None:
        self.tests, self.every = tests, every

    @staticmethod
    def _texts(look: _Look) -> tuple[Any, ...]:
        got = look.found.get("words")
        if got is None:
            e = look.event
            all_of = [e.message, *(_text(v) for v in e.more.values())]
            if not e.log.startswith("Windows "):
                all_of.append(e.raw)
            got = look.found["words"] = ("\n".join(all_of), "\n".join(all_of).lower())
        return got

    def fits(self, look: _Look, source: _Source) -> bool:
        texts = self._texts(look)
        return (all if self.every else any)(good(texts) for good, _ in self.tests)   # type: ignore[arg-type]

    def why(self, look: _Look, source: _Source) -> list[Reason]:
        texts = self._texts(look)
        return [Reason("", look.event.message, words) for good, words in self.tests if good(texts)][:None if self.every else 1]   # type: ignore[arg-type]

    def words(self) -> str:
        shown = [w for _, w in self.tests]
        return "anywhere in it: " + (" and " if self.every else " or ").join(shown[:12]) + (f", or {len(shown) - 12} more" if len(shown) > 12 else "")


class _Many(_Node):
    """Parts that are all needed, or any of which will do."""

    def __init__(self, parts: list[_Node], every: bool) -> None:
        self.parts, self.every = parts, every

    def fits(self, look: _Look, source: _Source) -> bool:
        for p in self.parts:
            if p.fits(look, source) != self.every:
                return not self.every
        return self.every

    def tails(self) -> "set[tuple[str, str]] | None":
        some = [p.tails() for p in self.parts]
        return _fewest(some) if self.every else _together(some)

    def possible(self, has: Callable[[str], bool], nothing: _Look, source: _Source) -> bool:
        return (all if self.every else any)(p.possible(has, nothing, source) for p in self.parts)

    def numbers(self) -> "frozenset[str] | None":
        some = [p.numbers() for p in self.parts]
        if self.every:
            return min((x for x in some if x is not None), key=len, default=None)
        return None if any(x is None for x in some) else frozenset().union(*some)   # type: ignore[arg-type]

    def why(self, look: _Look, source: _Source) -> list[Reason]:
        out: list[Reason] = []
        for p in self.parts:
            if p.fits(look, source):
                out += p.why(look, source)
                if not self.every:
                    break
        return out

    def words(self) -> str:
        return ("; and " if self.every else "; or ").join(p.words() for p in self.parts)


class _Not(_Node):
    def __init__(self, part: _Node) -> None:
        self.part = part

    def fits(self, look: _Look, source: _Source) -> bool:
        return not self.part.fits(look, source)


class _Named(_Node):
    def __init__(self, name: str, part: _Node) -> None:
        self.name, self.part = name, part
        self.fits = part.fits                                          # type: ignore[method-assign]
        self.words = part.words                                        # type: ignore[method-assign]
        self.tails = part.tails                                        # type: ignore[method-assign]
        self.possible = part.possible                                  # type: ignore[method-assign]
        self.numbers = part.numbers                                    # type: ignore[method-assign]

    def why(self, look: _Look, source: _Source) -> list[Reason]:
        return [Reason(x.field, x.value, x.test, self.name) for x in self.part.why(look, source)]


def _field(key: str, value: Any) -> _Node:
    name, *mods = str(key).split("|")
    mods = [m.strip().lower() for m in mods]
    for m in mods:
        if m not in _MODIFIERS:
            raise SigmaError(f"the modifier {m} isn't known ({key})")
    if "expand" in mods:
        raise SigmaError(f"it needs a list of your own names in place of {_text(value if not isinstance(value, list) else value[0])} ({key})")
    if {"i", "m", "s"} & set(mods) and "re" not in mods:
        raise SigmaError(f"{key} has a modifier that only goes with re")
    values = value if isinstance(value, list) else [value]
    if not values:
        raise SigmaError(f"{key} has an empty list of values")
    if any(isinstance(v, (dict, list)) for v in values):
        raise SigmaError(f"{key} has lists or maps for values")
    if not name:
        return _keywords(values, mods)
    return _Field([_tests(name, mods, v) for v in values], "all" in mods, "neq" in mods)


def _keywords(values: list[Any], mods: Sequence[str] = ()) -> _Node:
    tests: list[tuple[Callable[[Any], bool], str]] = []
    for v in values:
        if v is None or _text(v) == "":
            raise SigmaError("one of its keywords is empty")
        if "re" in mods:
            try:
                pattern = Pattern(_text(v), "i" in mods, "m" in mods, "s" in mods)
            except PatternError as e:
                raise SigmaError(e.message) from None
            tests.append((lambda texts, pattern=pattern: pattern.search(texts[0]), f"the pattern {v}"))   # type: ignore[misc]
            continue
        if set(mods) - {"all", "contains", "cased", "windash"}:
            raise SigmaError(f"{'|'.join(mods)} can't be done to keywords")
        shape = _starred(_dashed(_shape(_text(v))) if "windash" in mods else _shape(_text(v)), True, True)
        good, which = _wild(shape, "cased" in mods), 0 if "cased" in mods else 1
        tests.append((lambda texts, good=good, which=which: good(texts[which]), _text(v)))   # type: ignore[misc]
    return _Keywords(tests, "all" in mods)


def _selection(name: str, got: Any) -> _Node:
    """A named part of the detection."""
    if isinstance(got, dict):
        if not got:
            raise SigmaError(f"{name} is empty")
        parts = [_field(k, v) for k, v in got.items()]
        return parts[0] if len(parts) == 1 else _Many(parts, True)
    if isinstance(got, list) and got:
        maps = [x for x in got if isinstance(x, dict)]
        words = [x for x in got if not isinstance(x, dict)]
        if any(isinstance(x, list) for x in words):
            raise SigmaError(f"{name} has a list inside a list")
        parts = [_selection(name, x) for x in maps] + ([_keywords(words)] if words else [])
        return parts[0] if len(parts) == 1 else _Many(parts, False)
    if got is None or got == []:
        raise SigmaError(f"{name} is empty")
    return _keywords([got])


_WORDS = re.compile(r"\s*(?:([()|])|([^\s()|]+))")


class _Condition:
    """Reads a condition: which parts have to fit."""

    def __init__(self, text: str, parts: Mapping[str, _Node]) -> None:
        self.text, self.parts = text, parts
        self.words = [m[1] or m[2] for m in _WORDS.finditer(text)]
        self.i = 0
        self.deep = 0

    def wrong(self, message: str) -> SigmaError:
        return SigmaError(f"{message}, in its condition: {self.text[:120]}")

    def peek(self) -> str:
        return self.words[self.i].lower() if self.i < len(self.words) else ""

    def whole(self) -> _Node:
        if "|" in self.words or re.search(r"(?:^|\s)near(?:\s|$)", self.text):
            raise SigmaError("it counts events, or compares several, in an old way that Sigma has given up")
        got = self.any_of()
        if self.i < len(self.words):
            raise self.wrong(f"{self.words[self.i]} wasn't expected")
        return got

    def any_of(self) -> _Node:
        self.deep += 1
        if self.deep > _DEEPEST:
            raise self.wrong("there are too many brackets inside each other")
        some = [self.all_of()]
        while self.peek() == "or":
            self.i += 1
            some.append(self.all_of())
        self.deep -= 1
        return some[0] if len(some) == 1 else _Many(some, False)

    def all_of(self) -> _Node:
        some = [self.one()]
        while self.peek() == "and":
            self.i += 1
            some.append(self.one())
        return some[0] if len(some) == 1 else _Many(some, True)

    def one(self) -> _Node:
        turned = False
        while self.peek() == "not":
            self.i += 1
            turned = not turned
        word = self.peek()
        if not word or word in ("and", "or", ")"):
            raise self.wrong("something is missing")
        name = self.words[self.i]
        self.i += 1
        if word == "(":
            got = self.any_of()
            if self.peek() != ")":
                raise self.wrong("a ( is never closed")
            self.i += 1
        elif self.peek() == "of" and name not in self.parts:
            if word not in ("1", "any", "all"):
                raise self.wrong(f"{name} of isn't known: there are 1 of and all of")
            self.i += 1
            which = self.words[self.i] if self.i < len(self.words) else ""
            self.i += 1
            if which.lower() == "them":
                some = [p for k, p in self.parts.items() if not k.startswith("_")]
            else:
                like = re.compile(".*".join(re.escape(x) for x in re.split(r"\*+", which)))
                some = [p for k, p in self.parts.items() if like.fullmatch(k)] if which.count("*") < 4 else []
            if not some:
                raise self.wrong(f"nothing in the rule is called {which or 'that'}")
            got = _Many(some, word == "all")
        elif name in self.parts:
            got = self.parts[name]
        else:
            raise self.wrong(f"nothing in the rule is called {name}")
        return _Not(got) if turned else got


# ---------------------------------------------------------------------- rules
@dataclass
class SigmaRule:
    """A detection rule: its ``title``, how serious what it finds is (``level``, one of :data:`RULE_LEVELS`), what it's about, who wrote it (``author``, as the
    rule has it), the ``tags`` its author gave it, what else could set it off (``false_positives``), the kind of log it's ``for_log``, in words, and what
    its author says has to be turned on for that (``needs``). ``name`` is what other rules call it, if its author gave it one.
    ``detection`` and ``logsource`` are as they're written in the file, ``path``."""
    title: str
    level: str = "medium"
    id: str = ""
    status: str = ""
    description: str = ""
    author: str = ""
    date: str = ""
    references: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    false_positives: list[str] = field(default_factory=list)
    logsource: dict[str, Any] = field(default_factory=dict)
    detection: dict[str, Any] = field(default_factory=dict)
    path: str = ""
    for_log: str = ""
    needs: str = ""
    name: str = ""
    _parts: dict[str, _Node] = field(default_factory=dict, repr=False)
    _whole: _Node = field(default_factory=_Node, repr=False)
    _source: "_Source | None" = field(default=None, repr=False)

    @property
    def key(self) -> str:
        """What tells it from other rules: its ``id``, or its title if it has none."""
        return self.id or self.title

    @property
    def seriousness(self) -> int:
        """Its level as a number, 0 to 4."""
        return RULE_LEVELS.index(self.level)

    def is_for(self, event: Event) -> bool:
        """Whether an event is of the kind the rule is for."""
        return any(k in self._source.kinds for k in _kinds(event)) if self._source else False

    def fits(self, event: "Event | _Look") -> bool:
        """Whether an event is what the rule looks for.

        :raises PatternError: a pattern in the rule was made to take as long as it can, and was given up
        """
        if isinstance(event, Event):
            if not self.is_for(event):
                return False
            event = _Look(event)
        source = self._source
        assert source is not None
        for name, start in source.only:
            if not any(x.startswith(start.lower()) for x in event.lower(source, name)):
                return False
        return self._whole.fits(event, source)

    def why(self, event: Event) -> list[Reason]:
        """What in an event made the rule fit: only what has to be there, not what mustn't."""
        assert self._source is not None
        return list(dict.fromkeys(self._whole.why(_Look(event), self._source)))

    def tells(self, event: Event) -> tuple[str, str, str]:
        """What a rule that isn't from a file has to say about an event it found: in a line, and the field and the value it's about. Others say nothing."""
        return "", "", ""

    @property
    def condition(self) -> str:
        """Which of its parts have to fit, as the rule has it."""
        got = self.detection.get("condition")
        return " or ".join(f"({x})" for x in got) if isinstance(got, list) and len(got) > 1 else str(got[0] if isinstance(got, list) else got)

    def parts(self) -> list[tuple[str, str]]:
        """What it looks for: the name the rule has for each part, and what that is in words."""
        return [(k, v.words()) for k, v in self._parts.items()]


def _many(v: Any) -> list[str]:
    return [_text(x) for x in v if x is not None] if isinstance(v, list) else [_text(v)] if v not in (None, "") else []


def _level(doc: Mapping[str, Any]) -> str:
    level = _text(doc.get("level") or "medium").strip().lower()
    if level not in RULE_LEVELS:
        raise SigmaError(f"its level is {level[:40]}: there are {', '.join(RULE_LEVELS)}")
    return level


def _about(doc: Mapping[str, Any]) -> dict[str, Any]:
    """What a rule says about itself, which is the same for both kinds."""
    return {"id": _text(doc.get("id")), "status": _text(doc.get("status")), "description": _text(doc.get("description")).strip(), "author": ", ".join(_many(doc.get("author"))),
            "date": _text(doc.get("date")), "references": _many(doc.get("references")), "tags": _many(doc.get("tags")), "false_positives": _many(doc.get("falsepositives")),
            "name": _text(doc.get("name")).strip()}


def _rule(doc: Mapping[str, Any], path: str) -> SigmaRule:
    title = _text(doc.get("title") or doc.get("name")).strip()
    if not title:
        raise SigmaError("it has no title")
    detection, logsource = doc.get("detection"), doc.get("logsource")
    if not isinstance(detection, dict) or not isinstance(logsource, dict):
        raise SigmaError("it needs a logsource and a detection, with something under each")
    out = SigmaRule(title, _level(doc), **_about(doc), logsource=dict(logsource), detection=dict(detection), path=path)
    said = {k: v for k, v in detection.items() if k not in ("condition", "timeframe")}
    if "timeframe" in detection:
        raise SigmaError("it's about several events in some time, in an old way that Sigma has given up")
    conditions = detection.get("condition")
    conditions = conditions if isinstance(conditions, list) else [conditions]
    if not conditions or any(not isinstance(c, str) or not c.strip() for c in conditions):
        raise SigmaError("it has no condition")
    out._parts = {str(k): _Named(str(k), _selection(str(k), v)) for k, v in said.items()}
    some = [_Condition(c, out._parts).whole() for c in conditions]
    out._whole = some[0] if len(some) == 1 else _Many(some, False)
    out._source = _source(logsource)                                   # last, so that a rule with a mistake is told of the mistake
    out.for_log = out._source.words
    out.needs = " ".join(_text(logsource.get("definition")).split()).removeprefix("Requirements: ")
    return out


# --------------------------------------------------- rules over several events
#: The kinds of rule over several events: how each is written, and what it is in words.
CORRELATIONS = {"event_count": "so many events", "value_count": "so many different values", "value_sum": "values that come to so much", "value_avg": "values that are so much on average",
                "temporal": "several things, in any order", "temporal_ordered": "one thing, and then another"}
_HOW_MANY: dict[str, tuple[str, Callable[[Any, Any], bool]]] = {
    "gte": ("{} or more", lambda a, b: a >= b), "gt": ("more than {}", lambda a, b: a > b), "lte": ("at most {}", lambda a, b: a <= b), "lt": ("fewer than {}", lambda a, b: a < b),
    "eq": ("exactly {}", lambda a, b: a == b), "neq": ("any number but {}", lambda a, b: a != b)}
_SPANS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
_LONGEST_CHAIN = 20


def _span(seconds: float) -> str:
    """A length of time in words: ``3 min 5 s``."""
    left = int(seconds)
    out = []
    for one, name in ((86400, "d"), (3600, "h"), (60, "min"), (1, "s")):
        if left >= one:
            out.append(f"{left // one} {name}")
            left %= one
    return " ".join(out[:2]) or "a second"


@dataclass
class SigmaCorrelation(SigmaRule):
    """A rule over several events: so many in so long, many different values, or one thing and then another. ``kind`` is one of :data:`CORRELATIONS`, and ``of`` the
    rules that say which events it goes by, which can be rules over several events themselves. The events count together if the fields in
    ``group_by`` are the same in them, and if they're within ``seconds`` of each other. ``how_many`` is what the count has to be, as pairs such as
    ``("gte", 10)``, and ``counted`` the fields whose values are counted or added up. ``generate`` says that the rules in ``of`` are for use by themselves too."""
    kind: str = "event_count"
    of: list[SigmaRule] = field(default_factory=list)
    group_by: list[str] = field(default_factory=list)
    seconds: int = 0
    how_many: list[tuple[str, float]] = field(default_factory=list)
    counted: list[str] = field(default_factory=list)
    aliases: dict[str, dict[str, str]] = field(default_factory=dict)
    generate: bool = False
    _refs: list[str] = field(default_factory=list, repr=False)
    _said: set[str] = field(default_factory=set, repr=False)           # what its author wrote in it
    _named: list[list[str]] = field(default_factory=list, repr=False)  # for each rule, what the fields of group_by are called there

    def is_for(self, event: Event) -> bool:
        """Whether an event is of a kind that one of its rules is for."""
        return any(r.is_for(event) for r in self.of)

    def fits(self, event: "Event | _Look") -> bool:
        """Whether an event is one that it counts: one event is never all it looks for."""
        if isinstance(event, _Look):
            event = event.event
        return any(r.fits(event) for r in self.of)

    def why(self, event: Event) -> list[Reason]:
        """What in an event made it count."""
        return next((r.why(event) for r in self.of if r.fits(event)), [])

    @property
    def bases(self) -> list[SigmaRule]:
        """The rules about one event that it comes down to."""
        return [x for r in self.of for x in (r.bases if isinstance(r, SigmaCorrelation) else [r])]

    def enough(self, count: float) -> bool:
        """Whether a count is what it looks for."""
        return all(_HOW_MANY[how][1](count, n) for how, n in self.how_many)

    @property
    def at_the_end(self) -> bool:
        """Whether it can only be told once the time is over: ``fewer than 5`` is true of every beginning."""
        return self.kind == "value_avg" or any(how not in ("gt", "gte") for how, _ in self.how_many)

    @property
    def least(self) -> int:
        """The smallest count that's enough, when more always is too."""
        return max(1, max(math.floor(n) + 1 if how == "gt" else math.ceil(n) for how, n in self.how_many))

    @property
    def condition(self) -> str:
        """What has to happen, in words."""
        many = " and ".join(_HOW_MANY[how][0].format(f"{n:,}") for how, n in self.how_many)
        names = [r.title for r in self.of]
        if self.kind in ("temporal", "temporal_ordered"):
            joined = ", then ".join(names) if self.kind == "temporal_ordered" else " and ".join(names)
            what = joined if self.least == len(names) else f"{many} of these{', in this order' if self.kind == 'temporal_ordered' else ''}: {'; '.join(names)}"
        elif self.kind == "event_count":
            what = f"there are {many} events"
        elif self.kind == "value_count":
            what = f"there are {many} different values of {' and '.join(self.counted)}"
        else:
            what = f"the values of {self.counted[0]} {'come to' if self.kind == 'value_sum' else 'are on average'} {many}"
        return f"{what}, within {_span(self.seconds)}" + (f", with the same {' and '.join(self.group_by)}" if self.group_by else "")

    def parts(self) -> list[tuple[str, str]]:
        """The rules it goes by, and what each looks for, in words."""
        return [(r.title, r.condition if isinstance(r, SigmaCorrelation) else f"{'; '.join(f'{name}: {words}' for name, words in r.parts())} (goes off when: {r.condition})") for r in self.of]

    def _find(self, rules: list[SigmaRule]) -> None:
        """Take the rules it goes by, now that they're known."""
        self.of = rules
        self._named = []
        for ref, r in zip(self._refs, rules):
            names = []
            for x in self.group_by:
                there = self.aliases.get(x)
                got = x if there is None else there.get(ref) or there.get(r.name) or there.get(r.id)
                if not got:
                    raise SigmaError(f"{x} stands for other fields, but it doesn't say which in {ref}")
                names.append(got)
            self._named.append(names)
            if isinstance(r, SigmaCorrelation) and r.at_the_end:
                raise SigmaError(f"it goes by {ref}, which can only be told once its time is over")
        if "level" not in self._said:
            self.level = max((r.level for r in rules), key=RULE_LEVELS.index)
        self._source, self._whole = rules[0]._source, rules[0]._whole
        self.for_log = " and ".join(dict.fromkeys(r.for_log for r in self.bases))
        self.needs = " ".join(dict.fromkeys(r.needs for r in rules if r.needs))

def _correlation(doc: Mapping[str, Any], path: str) -> SigmaCorrelation:
    """A rule over several events, which doesn't know yet which rules it goes by."""
    title = _text(doc.get("title") or doc.get("name")).strip()
    if not title:
        raise SigmaError("it has no title")
    got = doc.get("correlation")
    if not isinstance(got, dict):
        raise SigmaError("there's nothing under its correlation")
    if "detection" in doc:
        raise SigmaError("it has a detection and a correlation, which have to be two rules")
    unknown = set(got) - {"type", "rules", "group-by", "timespan", "condition", "aliases", "generate"}
    if unknown:
        raise SigmaError(f"its correlation has {sorted(map(_text, unknown))[0][:40]}, which isn't known")
    out = SigmaCorrelation(title, _level(doc), **_about(doc), detection=dict(got), path=path)
    out._said = set(map(_text, doc))
    out.kind = kind = _text(got.get("type")).strip().lower()
    if kind == "value_percentile":
        raise SigmaError("it's a value_percentile, and Sigma doesn't say enough about how that's worked out")
    if kind not in CORRELATIONS:
        raise SigmaError(f"its correlation is of the type {kind[:40] or 'nothing'}: there are {', '.join(CORRELATIONS)}")
    out._refs = [x.strip() for x in _many(got.get("rules"))]
    if not out._refs or len(set(out._refs)) != len(out._refs) or len(out._refs) > 100:
        raise SigmaError("its correlation needs rules: the names or ids of the rules it goes by, each of them once")
    out.group_by = list(dict.fromkeys(x.strip() for x in _many(got.get("group-by"))))
    m = re.fullmatch(r"(\d{1,8})([smhdw])", _text(got.get("timespan")).strip())
    if not m or not 0 < int(m[1]) * _SPANS[m[2]] <= 400 * 86400:
        raise SigmaError(f"its timespan is {_text(got.get('timespan'))[:40] or 'missing'}: it's a number with s, m, h or d, such as 10m")
    out.seconds = int(m[1]) * _SPANS[m[2]]
    aliases = got.get("aliases") or {}
    if not isinstance(aliases, dict) or any(not isinstance(v, dict) or not v for v in aliases.values()):
        raise SigmaError("its aliases need, under each name, the rules and the field that it is in each")
    out.aliases = {_text(k): {_text(r): _text(f) for r, f in v.items()} for k, v in aliases.items()}
    how = got.get("condition")
    in_time = kind in ("temporal", "temporal_ordered")
    if how is None and in_time:
        how = {"gte": len(out._refs)}
    if not isinstance(how, dict):
        raise SigmaError("its correlation needs a condition, such as gte: 10")
    out.counted = _many(how.get("field"))
    for k, n in how.items():
        if k == "field":
            continue
        if k not in _HOW_MANY:
            raise SigmaError(f"its condition has {_text(k)[:40]}: there are {', '.join(_HOW_MANY)}")
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n):
            raise SigmaError(f"its condition has {k}: {_text(n)[:40]}, which isn't a number")
        out.how_many.append((k, n))
    if not out.how_many:
        raise SigmaError("its correlation needs a condition, such as gte: 10")
    if kind.startswith("value_") and not out.counted:
        raise SigmaError("its condition doesn't say which field's values it's about")
    if kind in ("value_sum", "value_avg") and len(out.counted) > 1:
        raise SigmaError("it adds up the values of several fields, and there can only be one")
    if in_time and out.at_the_end:
        raise SigmaError("it wants something not to happen, and its condition can only be gte or gt")
    if in_time and out.least > len(out._refs):
        raise SigmaError(f"it wants {out.least:,} rules, and goes by {len(out._refs)}")
    if not out.at_the_end and kind != "value_sum" and out.least > 1_000_000:
        raise SigmaError("it counts further than a million")
    out.generate = got.get("generate") is True or doc.get("generate") is True
    return out


_Book = dict[str, "list[tuple[str, SigmaRule | str]]"]                 # by name and by id: the file each is in, and the rule or why it can't be used


def _write_down(book: _Book, names: Iterable[str], path: str, rule: "SigmaRule | str") -> None:
    for x in dict.fromkeys(names):
        if x:
            book.setdefault(x, []).append((path, rule))


def _put_together(rules: list[SigmaRule], book: _Book) -> tuple[list[SigmaRule], list[tuple[SigmaRule, str]]]:
    """Find the rules that those over several events go by: what can be used then, and what can't, with why."""
    done: dict[int, str] = {}                                          # by the id() of each: "" if it can be used, or why not

    def find(rule: SigmaCorrelation, above: tuple[int, ...]) -> str:
        if id(rule) in above:
            return "it goes by itself, in a circle"
        if id(rule) in done:
            return done[id(rule)]
        if len(above) > _LONGEST_CHAIN:
            return "it goes by rules that go by rules, too deep"
        some: list[SigmaRule] = []
        why = ""
        for ref in rule._refs:
            there = book.get(ref, [])
            near = [x for path, x in there if path == rule.path] or [x for _, x in there]
            good = list({id(x): x for x in near if isinstance(x, SigmaRule)}.values())
            if len(good) > 1:
                why = f"it goes by {ref}, and there are {len(good)} rules called that"
            elif not good:
                why = f"it goes by {ref}, which can't be used: {near[0]}" if near else f"it goes by {ref}, and there's no rule with that name or id"
            elif isinstance(good[0], SigmaCorrelation) and (inner := find(good[0], (*above, id(rule)))):
                why = inner if inner.startswith("it goes by itself") else f"it goes by {ref}, which can't be used: {inner}"
            else:
                some.append(good[0])
                continue
            break
        if not why:
            try:
                rule._find(some)
            except SigmaError as e:
                why = e.message
        done[id(rule)] = why
        return why
    good, bad = [], []
    for rule in rules:
        why = find(rule, ()) if isinstance(rule, SigmaCorrelation) else ""
        if why:
            bad.append((rule, why))
        else:
            good.append(rule)
    return good, bad


def _parse(text: str, path: str, book: _Book) -> tuple[list[SigmaRule], list[tuple[str, str]]]:
    """The rules in a text, before those over several events know which they go by, and what can't be used."""
    try:
        docs = parse_yaml_all(text)
    except YamlError as e:
        raise SigmaError(e.message, hint=e.hint) from None
    rules: list[SigmaRule] = []
    not_used: list[tuple[str, str]] = []
    seen = False
    for doc in docs:
        if not isinstance(doc, dict) or not ({"detection", "correlation", "filter"} & set(doc) or "action" in doc):
            continue
        seen = True
        name = _text(doc.get("title") or doc.get("name")).strip() or os.path.basename(path) or "a rule without a title"
        try:
            if "action" in doc:
                raise SigmaError("it's in several parts (action), in an old way that Sigma has given up")
            if "filter" in doc:
                raise SigmaError("it's an exception to other rules, which isn't read yet")
            rules.append(_correlation(doc, path) if "correlation" in doc else _rule(doc, path))
        except SigmaError as e:
            not_used.append((name, e.message))
            _write_down(book, (_text(doc.get("name")).strip(), _text(doc.get("id"))), path, e.message)
    if not seen:
        raise SigmaError("there's no rule in it")
    return rules, not_used


def parse_rules(text: str, path: str = "") -> tuple[list[SigmaRule], list[tuple[str, str]]]:
    """The rules in a YAML text, and what couldn't be used: the name of each such rule, and why.

    :param path: the file it's from
    :raises SigmaError: it isn't YAML that can be read, or there's no rule in it
    """
    book: _Book = {}
    rules, not_used = _parse(text, path, book)
    for rule in rules:
        _write_down(book, (rule.name, rule.id), path, rule)
    rules, bad = _put_together(rules, book)
    return rules, not_used + [(rule.title, why) for rule, why in bad]


@dataclass
class RuleFiles:
    """What :func:`read_rules` found: the ``rules``, and what's ``not_used``: the name of each such rule, why, and its file. ``others`` counts the
    files in the folders that are YAML but no rules, ``notes`` are what's worth knowing about where they're from, and ``problems`` what else couldn't be read."""
    rules: list[SigmaRule] = field(default_factory=list)
    not_used: list[tuple[str, str, str]] = field(default_factory=list)
    others: int = 0
    notes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def reasons(self) -> list[tuple[str, int]]:
        """Why rules can't be used, and how many each reason keeps out, the commonest first."""
        out: dict[str, int] = {}
        for _, why, _ in self.not_used:
            out[why] = out.get(why, 0) + 1
        return sorted(out.items(), key=lambda x: (-x[1], x[0]))


def _packed_rules(path: Path) -> "Iterator[tuple[Path, Callable[[], bytes]]]":
    """The rule files in a .zip file, each with what reads it. Nothing is unpacked to the disk."""
    try:
        with zipfile.ZipFile(path) as z:
            files = sorted((x for x in z.infolist() if x.filename.lower().endswith((".yml", ".yaml")) and not x.is_dir()), key=lambda x: x.filename)
            if len(files) > 50_000:
                raise SigmaError(f"{path}: there are too many files in it")

            def read(x: zipfile.ZipInfo) -> bytes:
                with z.open(x) as f:
                    got = f.read(_BIGGEST + 1)                         # whatever size it says it has
                if len(got) > _BIGGEST:
                    raise SigmaError("it's too big to be a rule")
                return got
            for x in files:
                yield path / x.filename, lambda x=x: read(x)           # type: ignore[misc]
    except (zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, EOFError) as e:
        raise SigmaError(f"{path}: it's damaged, or isn't a .zip file: {e}") from None


def _rule_files(given: Path) -> "Iterator[tuple[Path, Callable[[], bytes]]]":
    if given.suffix.lower() == ".zip" and given.is_file():
        yield from _packed_rules(given)
        return
    if given.is_dir():
        files = sorted(Path(top) / name for top, folders, names in os.walk(given) for name in names if name.lower().endswith((".yml", ".yaml")) and not name.startswith("."))
    else:
        files = [given]

    def read(path: Path) -> bytes:
        if path.stat().st_size > _BIGGEST:
            raise SigmaError("it's too big to be a rule")
        return path.read_bytes()
    for path in files:
        yield path, lambda path=path: read(path)                       # type: ignore[misc]


def read_rules(paths: Iterable["str | os.PathLike[str]"]) -> RuleFiles:
    """Read Sigma rules from files, from folders with everything in them, and from .zip files of them. A rule that's there twice, with the same ``id``, is used
    once.

    :raises SigmaError: a file that's named can't be read, or there's no rule in any of it
    """
    out = RuleFiles()
    ids: dict[str, SigmaRule] = {}
    book: _Book = {}
    for given in paths:
        given = Path(given).expanduser()
        for path, read in _rule_files(given):
            try:
                rules, not_used = _parse(read().decode("utf-8-sig"), str(path), book)
            except (OSError, UnicodeDecodeError, SigmaError) as e:
                why = e.message if isinstance(e, SigmaError) else "it isn't text in UTF-8" if isinstance(e, UnicodeDecodeError) else e.strerror or str(e)
                if path == given:
                    raise SigmaError(f"{path}: {why}") from None
                if why == "there's no rule in it":
                    out.others += 1
                else:
                    out.not_used.append((path.name, why, str(path)))
                continue
            out.not_used += [(name, why, str(path)) for name, why in not_used]
            for rule in rules:
                if rule.id and rule.id in ids:
                    if ids[rule.id].detection != rule.detection:
                        out.not_used.append((rule.title, f"another rule has the same id: {ids[rule.id].path}", str(path)))
                    else:
                        _write_down(book, (rule.name, rule.id), str(path), ids[rule.id])
                    continue
                _write_down(book, (rule.name, rule.id), str(path), rule)
                ids[rule.id or f"{path}:{rule.title}"] = rule
                out.rules.append(rule)
    out.rules, bad = _put_together(out.rules, book)
    out.not_used += [(rule.title, why, rule.path) for rule, why in bad]
    if not out.rules and not out.not_used:
        raise SigmaError("there are no rules there", hint="Sigma rules are files that end in .yml, or a .zip of them")
    return out
