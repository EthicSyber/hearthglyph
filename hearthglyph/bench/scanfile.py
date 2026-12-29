"""Scans kept as files, what's new since an earlier one, and reports to keep or print.

::

    save_scan(scan, "monday.json")
    found = compare(load_scan("monday.json"), scan)
    for c in found.new:                               # devices, ports, weaknesses and faults that weren't there before
        print(c.address, c.text)
    save_scan(scan, "report.html", found)             # a page to read or print (.csv is a table)

A device is known again by its hardware address, or else by its address or its name, so one that got another address isn't
new. Only what both scans looked at is compared: a port that wasn't tried last time isn't called new, and ``notes`` say so.

A saved scan says a lot about a network, so keep it to yourself.
"""
from __future__ import annotations

import csv
import html
import io
import ipaddress
import json
import math
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..errors import HearthglyphException, HearthValueError, StorageError
from .checks import SEVERITIES, Finding
from .decoders import _clean
from .ports import PortResult
from .portscan import DevicePorts, parse_spec
from .scan import Host, Scan, _mac
from .services import Certificate, Product, Service
from .weaknesses import _CVE, NOTICE, REACH, Report, Weakness, compare_versions

__all__ = ["save_scan", "load_scan", "read_scan", "scan_json", "scan_csv", "scan_html", "compare", "remember", "Comparison", "Change", "ScanFileError"]

FORMAT = 1
_MOST = 50_000_000                                    # bytes of a file that's read
_LONGEST = 2000                                       # letters of anything in it


class ScanFileError(HearthValueError):
    """A file that isn't a saved scan, or says something a scan can't."""


# ------------------------------------------------------------------------ writing
def scan_json(scan: Scan) -> str:
    """A scan as the JSON that :func:`load_scan` reads."""
    return json.dumps({"hearthglyph": "scan", "format": FORMAT, **scan.to_dict()}, indent=1, ensure_ascii=False) + "\n"


def _plain(text: str) -> str:
    """Text for a spreadsheet: a device picks its own name, so don't let that be a formula."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def scan_csv(scan: Scan) -> str:
    """A scan as a table: a row for each open port if ports were tried, or else for each device."""
    text = io.StringIO()
    out = csv.writer(text, lineterminator="\n")
    if not scan.ports:
        out.writerow(["address", "name", "what", "mac", "ms", "how", "quiet"])
        for h in scan.found:
            out.writerow([h.address, _plain(h.name), _plain(h.what), h.mac, "" if h.ms is None else round(h.ms, 1), " ".join(sorted(h.how)),
                          "yes" if h.quiet else ""])
        return text.getvalue()
    out.writerow(["address", "name", "proto", "port", "usually", "service", "product", "version", "system", "ms",
                  "weaknesses", "maybe", "used by attackers", "update to", "checks"])
    for h in scan.found:
        for r in h.checked.open if h.checked is not None else ():
            p = r.found.products[0] if r.found is not None and r.found.products else Product("")
            w = next(iter(r.weak or ()), None)
            out.writerow([h.address, _plain(h.name), r.proto, r.port, r.service, r.found.service if r.found is not None else "",
                          _plain(p.name), _plain(p.version), _plain(p.system), "" if r.ms is None else round(r.ms, 1),
                          *([len(w.likely), len(w.found) - len(w.likely), " ".join(x.cve for x in w.exploited), w.update_to]
                            if w is not None and not w.problem else [""] * 4), " ".join(f.name for f in r.checks or ())])
    return text.getvalue()


def save_scan(scan: Scan, path: "str | Path", since: "Comparison | None" = None) -> Path:
    """Save a scan, by the name's ending: ``.json`` to open or compare later, ``.html`` for a report (with what's new, if
    ``since`` is given) or ``.csv`` for a table.

    :raises ScanFileError: it ends in something else
    :raises StorageError: it can't be written
    """
    from ..term.store import atomic_write
    path = Path(path).expanduser()
    kind = path.suffix.lower()
    if kind not in (".json", ".html", ".htm", ".csv"):
        raise ScanFileError(f"{path.name} should end in .json, .html or .csv", hint=".json can be opened again and compared")
    text = scan_json(scan) if kind == ".json" else scan_csv(scan) if kind == ".csv" else scan_html(scan, since)
    return atomic_write(path, text)


# ------------------------------------------------------------------------ reading
class _Row:
    """One JSON object, read with care: a file can come from anybody."""

    def __init__(self, data: Any, where: str):
        if not isinstance(data, dict):
            raise ScanFileError(f"{where} should be an object, in {{}}")
        self.data, self.where = data, where

    def _get(self, key: str, kinds: Any, usual: Any, what: str) -> Any:
        got = self.data.get(key, usual)
        if got is None:
            return usual
        if not isinstance(got, kinds) or isinstance(got, bool) and kinds is not bool:
            raise ScanFileError(f"{self.where}: {key} should be {what}")
        return got

    def text(self, key: str) -> str:
        return _clean(self._get(key, str, "", "text")[:_LONGEST])

    def number(self, key: str) -> "float | None":
        got = self._get(key, (int, float), None, "a number")
        try:
            if got is not None and not math.isfinite(got):
                raise OverflowError
        except OverflowError:
            raise ScanFileError(f"{self.where}: {key} is too big") from None
        return got

    def yes(self, key: str) -> bool:
        return self._get(key, bool, False, "true or false")

    def texts(self, key: str) -> list[str]:
        got = self._get(key, list, [], "a list")
        if not all(isinstance(x, str) for x in got):
            raise ScanFileError(f"{self.where}: {key} should be a list of texts")
        return [_clean(x[:_LONGEST]) for x in got]

    def rows(self, key: str) -> "list[_Row]":
        return [_Row(x, f"{self.where}, {key} {n}") for n, x in enumerate(self._get(key, list, [], "a list"), 1)]

    def one(self, key: str) -> "_Row | None":
        return None if self.data.get(key) is None else _Row(self.data[key], f"{self.where}, {key}")

    def ports(self, key: str) -> set[tuple[str, int]]:
        text = self._get(key, str, "", "ports")
        if not text:
            return set()
        try:
            got = parse_spec(text)
        except HearthglyphException as e:
            raise ScanFileError(f"{self.where}: {key}: {e.message}") from e
        return {("tcp", p) for p in got.tcp} | {("udp", p) for p in got.udp}


def _service(row: _Row) -> Service:
    c = row.one("certificate")
    days = None if c is None else c.number("days_left")
    return Service(row.text("service"), [Product(p.text("name"), p.text("version"), p.text("system"), p.text("cpe")) for p in row.rows("products")],
                   row.text("title"), row.text("said"), row.text("host"), row.text("runs"),
                   None if c is None else Certificate(c.text("subject"), c.text("issuer"), c.texts("names"), None if days is None else int(days), c.text("tls")),
                   row.text("note"))


def _report(row: _Row) -> Report:
    p = row.one("product") or _Row({}, row.where)
    found = []
    for w in row.rows("found"):
        cve, reach = w.text("cve"), w.text("reach")
        if not _CVE.fullmatch(cve):
            raise ScanFileError(f"{w.where}: {cve[:30]!r} isn't a number like CVE-2024-6387")
        score = w.number("score")
        if score is not None and not 0 <= score <= 10:
            raise ScanFileError(f"{w.where}: a score is from 0 to 10")
        found.append(Weakness(cve, score, reach if reach in REACH else "", w.text("text"), w.text("exploited"), w.yes("ransomware"), w.text("fixed"),
                              w.text("last"), "likely" if w.text("sure") == "likely" else "unsure", w.text("why")))
    date = row.text("list")
    return Report(Product(p.text("name"), p.text("version"), p.text("system"), p.text("cpe")), date, found, row.text("problem"), row.text("maker"),
                  row.text("look"), age=f"list of {date}" if date else "")


def _port(row: _Row) -> PortResult:
    port, proto = row.number("port"), row.text("proto") or "tcp"
    if not isinstance(port, int) or not 0 < port < 65536 or proto not in ("tcp", "udp"):
        raise ScanFileError(f"{row.where}: port is from 1 to 65535, and proto tcp or udp")
    found, checks = row.one("found"), None
    if row.data.get("checks") is not None:
        checks = [Finding(c.text("name"), c.text("title"), c.text("severity"), c.text("text"), c.text("why"), c.text("fix")) for c in row.rows("checks")]
        bad = next((f.severity for f in checks if f.severity not in SEVERITIES), None)
        if bad is not None:
            raise ScanFileError(f"{row.where}: severity {bad[:30]!r} isn't one of {', '.join(SEVERITIES)}")
    return PortResult(port, "open", row.number("ms"), row.text("banner"), proto=proto, found=None if found is None else _service(found),
                      weak=None if row.data.get("weaknesses") is None else [_report(w) for w in row.rows("weaknesses")], checks=checks)


def _address(text: str, where: str) -> str:
    try:
        return str(ipaddress.IPv4Address(text))
    except ValueError:
        raise ScanFileError(f"{where}: {text[:40]!r} isn't an address like 192.168.1.20") from None


def _host(row: _Row) -> Host:
    address = _address(row.text("address"), row.where)
    names = row.one("names") or _Row({}, row.where)
    ports = row.data.get("ports") or []
    if not isinstance(ports, list) or not all(type(p) is int and 0 < p < 65536 for p in ports):
        raise ScanFileError(f"{row.where}: ports should be a list of port numbers")
    h = Host(address, _mac(row.text("mac")), set(row.texts("how")), {_clean(k[:40]): names.text(k) for k in names.data}, set(row.texts("kinds")), row.text("model"),
             row.text("software"), row.number("ms"), set(ports), row.yes("this_computer"), row.yes("router"), row.yes("quiet"))
    tried = row.one("port_scan")
    if tried is not None:
        h.checked = DevicePorts(address, closed=tried.ports("closed_ports"), silent=tried.ports("silent_ports"))
        for p in tried.rows("open"):
            h.checked.add(_port(p))
    return h


def _targets(text: str, where: str) -> list[tuple[int, int]]:
    """The first and last of each run of addresses in ``192.168.1.1-192.168.1.254, 10.0.0.5``."""
    out = []
    for part in filter(None, (p.strip() for p in text.split(","))):
        a, _, b = part.partition("-")
        out.append((int(ipaddress.IPv4Address(_address(a.strip(), where))), int(ipaddress.IPv4Address(_address((b or a).strip(), where)))))
    return out


def read_scan(text: str, name: str = "the file") -> Scan:
    """A scan from the JSON that :func:`scan_json` or ``hearthglyph scan --format json`` gives. ``name`` is for messages.

    :raises ScanFileError: it isn't one
    """
    try:
        top = _Row(json.loads(text), name)
    except RecursionError:
        raise ScanFileError(f"{name} isn't a saved scan") from None
    except ValueError:
        raise ScanFileError(f"{name} isn't valid JSON", hint="save a scan as .json to open it again") from None
    if top.data.get("hearthglyph", "scan") != "scan" or not isinstance(top.data.get("hosts"), list):
        raise ScanFileError(f"{name} isn't a saved scan")
    if (top.number("format") or FORMAT) > FORMAT:
        raise ScanFileError(f"{name} was saved by a newer hearthglyph")
    asked, spec = top.number("asked") or 0, top.text("ports")
    top.ports("ports")                                                    # so that it's known to be readable
    _targets(top.text("targets"), name)
    scan = Scan(int(asked), top.number("started") or 0.0, top.number("seconds") or 0.0, {}, top.texts("notes"), top.yes("finished"), spec,
                top.text("targets"), top.texts("checks"))
    try:
        time.localtime(scan.started)
    except (OverflowError, OSError, ValueError):
        raise ScanFileError(f"{name}: started isn't a time") from None
    for row in top.rows("hosts"):
        h = _host(row)
        if h.address in scan.hosts:
            raise ScanFileError(f"{row.where}: {h.address} is there twice")
        scan.hosts[h.address] = h
    return scan


def load_scan(path: "str | Path") -> Scan:
    """Read a scan that :func:`save_scan` saved as ``.json``.

    :raises ScanFileError: it isn't one
    :raises StorageError: it can't be read
    """
    path = Path(path).expanduser()
    try:
        with open(path, "rb") as f:
            data = f.read(_MOST + 1)
    except OSError as e:
        raise StorageError(f"couldn't read {path}: {e.strerror or e}") from e
    if len(data) > _MOST:
        raise ScanFileError(f"{path.name} is far too big to be a saved scan")
    try:
        return read_scan(data.decode("utf-8-sig"), path.name)
    except UnicodeDecodeError:
        raise ScanFileError(f"{path.name} isn't a saved scan") from None


# ------------------------------------------------------------------------ comparing
@dataclass(frozen=True)
class Change:
    """One thing that's different: the ``address`` and ``name`` of the device, the ``port`` (0 if it's about all of it), its ``kind``
    (``device``, ``port``, ``program``, ``weakness`` or ``check``), whether it's ``new`` and worth a look, and ``text`` in words."""
    address: str
    name: str
    kind: str
    new: bool
    text: str
    port: int = 0

    @property
    def line(self) -> str:
        """All of it on one line."""
        who = f"{self.address} ({self.name})" if self.name else self.address
        return f"{who}: {self.text}"

    def to_dict(self) -> dict[str, Any]:
        return {"address": self.address, "name": self.name, "port": self.port, "kind": self.kind, "new": self.new, "text": self.text}


@dataclass
class Comparison:
    """What's different between two scans. ``before`` and ``now`` are when they started, ``changes`` the differences, in address
    order, and ``notes`` what couldn't be compared."""
    before: float
    now: float
    changes: list[Change] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def new(self) -> list[Change]:
        """Those worth a look: something that wasn't there before."""
        return [c for c in self.changes if c.new]

    @property
    def other(self) -> list[Change]:
        """The rest: what's gone, moved, updated or put right."""
        return [c for c in self.changes if not c.new]

    @property
    def text(self) -> str:
        """In a few words, such as ``2 new things to look at since 2026-12-28 14:05``."""
        n, rest = len(self.new), len(self.other)
        said = f"{n} new thing{'s' if n != 1 else ''} to look at" if n else "nothing new"
        return f"{said} since {when(self.before)}" + (f", and {rest} other change{'s' if rest != 1 else ''}" if rest else "")

    def to_dict(self) -> dict[str, Any]:
        return {"before": round(self.before, 3), "now": round(self.now, 3), "changes": [c.to_dict() for c in self.changes], "notes": list(self.notes)}


def when(seconds: float) -> str:
    """A time as ``2026-12-28 14:05``, on this computer's clock."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds)) if seconds else "a time that wasn't noted"


def _same(before: Scan, now: Scan) -> dict[str, Host]:
    """The earlier self of each device there now, by its address now."""
    out: dict[str, Host] = {}
    left = dict(before.hosts)
    names = Counter(h.name for h in now.hosts.values())

    def pair(fits: Any) -> None:
        for h in now.found:
            if h.address not in out:
                old = next((o for o in left.values() if fits(o, h)), None)
                if old is not None:
                    out[h.address] = left.pop(old.address)
    pair(lambda o, h: o.address == h.address and bool(h.mac) and o.mac == h.mac)
    pair(lambda o, h: bool(h.mac) and o.mac == h.mac)
    pair(lambda o, h: o.address == h.address and not (o.mac and h.mac))
    # phones change the address they made up, but keep their name
    pair(lambda o, h: bool(h.name) and o.name == h.name and names[h.name] == 1 and (not (o.mac and h.mac) or o.made_up and h.made_up))
    return out


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _opened(r: PortResult, now: str) -> str:
    """That a port is open, with what's there and what's wrong with it."""
    there = r.found.text or r.found.service if r.found is not None else ""
    out = [there or (f"usually {r.service}" if r.service else "not known what for")]
    out += [w.text for w in r.weak or () if w.likely]
    out += [f"{f.title} ({f.severity})" for f in r.checks or () if f.severity != "note"]
    return f"port {r.port}{'/udp' if r.proto == 'udp' else ''} is {now}: " + ", ".join(out)


def _programs(old: PortResult, r: PortResult) -> "list[tuple[bool, str]]":
    if old.found is None or r.found is None or not old.found.products or not r.found.products:
        return []
    had = {p.name: p for p in old.found.products}
    first, was = r.found.products[0], old.found.products[0]
    if first.name not in had and was.name not in {p.name for p in r.found.products}:
        return [(True, f"port {r.port} is now {first.text}, not {was.text}")]
    out = []
    for p in r.found.products:
        o = had.get(p.name)
        if o is not None and o.version and p.version and o.version != p.version:
            back = compare_versions(p.version, o.version) < 0
            out.append((back, f"port {r.port}: {p.name} went {'back ' if back else ''}from {o.version} to {p.version}"))
    return out


def _some(rows: Sequence[Weakness]) -> str:
    rows = sorted(rows, key=lambda w: (not w.exploited, -(w.score or 0)))
    return ", ".join(w.cve for w in rows[:4]) + (f" and {len(rows) - 4} more" if len(rows) > 4 else "")


def _weaknesses(old: PortResult, r: PortResult) -> "list[tuple[bool, str]]":
    out = []
    had = {w.product.cpe: w for w in old.weak or () if not w.problem}
    for report in r.weak or ():
        o = had.get(report.product.cpe)
        if o is None or report.problem:
            continue
        name = report.product.text
        likely, known, used = {w.cve for w in o.likely}, {w.cve for w in o.found}, {w.cve for w in o.exploited}
        fresh = [w for w in report.likely if w.cve not in likely]
        maybe = [w for w in report.found if w.sure != "likely" and w.cve not in known]
        now_used = [w for w in report.exploited if w.cve in known and w.cve not in used]
        gone = likely - {w.cve for w in report.found}
        if fresh:
            n = sum(bool(w.exploited) for w in fresh)
            out.append((True, f"port {r.port}: {_plural(len(fresh), 'more published weakness', 'more published weaknesses')} in {name}: {_some(fresh)}"
                        + (f". {_plural(n, 'is', 'are')} used by attackers" if n else "")))
        if now_used:
            out.append((True, f"port {r.port}: attackers are now known to use {_some(now_used)} in {name}"))
        if maybe:
            out.append((False, f"port {r.port}: {_plural(len(maybe), 'more weakness', 'more weaknesses')} that may or may not apply to {name}: {_some(maybe)}"))
        if gone:
            out.append((False, f"port {r.port}: {_plural(len(gone), 'published weakness', 'published weaknesses')} no longer "
                        f"{'applies' if len(gone) == 1 else 'apply'} to {name}"))
    return out


def compare(before: Scan, now: Scan) -> Comparison:
    """What's different in ``now``: new devices, ports, weaknesses and things checks saw, and what's gone or changed."""
    out = Comparison(before.started, now.started)
    earlier = _same(before, now)
    asked_before, asked_now = _targets(before.targets, "before"), _targets(now.targets, "now")

    def was_asked(address: str, runs: list[tuple[int, int]]) -> bool:
        n = int(ipaddress.IPv4Address(address))
        return not runs or any(a <= n <= b for a, b in runs)
    untried: set[tuple[str, int]] = set()
    unscanned = portless = 0
    unchecked: set[str] = set()

    for h in now.found:
        name = h.name

        def add(kind: str, new: bool, text: str, port: int = 0, h: Host = h, name: str = name) -> None:
            out.changes.append(Change(h.address, name, kind, new, text, port))
        old = earlier.get(h.address)
        if old is None:
            if h.quiet:                                                  # only remembered: it hasn't answered now either
                continue
            if not was_asked(h.address, asked_before):
                unscanned += 1
                continue
            what = f"a new device: {h.what or h.mac or 'nothing said what it is'}"
            if h.made_up:
                what += ". It makes up its hardware address, as phones do, so it may be one you know"
            add("device", True, what)
            for r in h.checked.open if h.checked is not None else ():
                add("port", True, _opened(r, "open"), r.port)
            continue
        if h.quiet and not old.quiet:
            add("device", False, "doesn't answer now")
        if old.address != h.address:
            add("device", False, f"was at {old.address}")
        if h.checked is None or h.quiet:
            continue
        if old.checked is None:
            portless += bool(h.checked.open)
            continue
        had = {(r.proto, r.port): r for r in old.checked.open}
        tried = set(had) | old.checked.closed | old.checked.silent
        for r in h.checked.open:
            o = had.pop((r.proto, r.port), None)
            if o is None:
                if (r.proto, r.port) in tried:
                    add("port", True, _opened(r, "open now"), r.port)
                else:
                    untried.add((r.proto, r.port))
                continue
            for new, text in _programs(o, r):
                add("program", new, text, r.port)
            for new, text in _weaknesses(o, r):
                add("weakness", new, text, r.port)
            if o.checks is None or r.checks is None:
                if r.checks:
                    unchecked |= {f.name for f in r.checks}
                continue
            seen = {f.name for f in o.checks}
            for f in r.checks:
                if f.name in seen:
                    continue
                if before.checks and f.name not in before.checks:
                    unchecked.add(f.name)
                else:
                    add("check", f.severity != "note", f"port {r.port}: {f.title}. {f.text}", r.port)
            still = {f.name for f in r.checks}
            for f in o.checks:
                if f.name not in still and (not now.checks or f.name in now.checks):
                    add("check", False, f"port {r.port}: no longer seen: {f.title}", r.port)
        for (proto, port), o in had.items():
            if (proto, port) in h.checked.closed or proto == "tcp" and (proto, port) in h.checked.silent:
                add("port", False, f"port {port}{'/udp' if proto == 'udp' else ''} isn't open any more", port)
    if now.finished:
        kept = {o.address for o in earlier.values()}
        for o in before.found:
            if o.address not in kept and not o.quiet and was_asked(o.address, asked_now):
                out.changes.append(Change(o.address, o.name, "device", False, "doesn't answer now"))
    out.changes.sort(key=lambda c: int(ipaddress.IPv4Address(c.address)))
    if unscanned:
        out.notes.append(f"{_plural(unscanned, 'device')} at addresses that weren't scanned last time")
    if portless:
        out.notes.append(f"{_plural(portless, 'device')} whose ports weren't tried last time")
    if untried:
        some = ", ".join(f"{p}{'/udp' if proto == 'udp' else ''}" for proto, p in sorted(untried, key=lambda x: x[1])[:12])
        out.notes.append(f"open ports that weren't tried last time: {some}" + (" and more" if len(untried) > 12 else ""))
    if unchecked:
        out.notes.append("seen by checks that weren't done last time: " + ", ".join(sorted(unchecked)))
    return out


def remember(before: Scan, now: Scan) -> Scan:
    """``now``, with the devices from ``before`` that aren't there any more, marked as quiet. Compare the next scan with this one,
    so that a phone that was asleep isn't new when it wakes up."""
    earlier = {o.address for o in _same(before, now).values()}
    hosts = dict(now.hosts)
    for address, h in before.hosts.items():
        if address not in earlier and address not in hosts:
            hosts[address] = replace(h, quiet=True, how=set(), here=False)
    return replace(now, hosts=hosts, notes=list(now.notes))


# ------------------------------------------------------------------------ the report
_STYLE = """
:root { color-scheme: light dark; --ink: #1f2328; --soft: #59636e; --page: #fff; --box: #f6f8fa; --line: #d1d9e0; --bad: #b42318; --warn: #8a5a00; --good: #1a7f37 }
@media (prefers-color-scheme: dark) { :root { --ink: #e6edf3; --soft: #9198a1; --page: #0d1117; --box: #151b23; --line: #3d444d; --bad: #ff8a80; --warn: #e3b341; --good: #56d364 } }
body { font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: var(--page); max-width: 60rem; margin: 2rem auto; padding: 0 1rem }
h1 { margin-bottom: 0 } h2 { margin-top: 2.5rem } h3 { margin: 0 }
.soft { color: var(--soft) } .bad { color: var(--bad) } .warn { color: var(--warn) } .good { color: var(--good) }
section.device { border: 1px solid var(--line); border-radius: 8px; padding: 1rem; margin: 1rem 0; overflow-wrap: anywhere }
.wide { overflow-x: auto } table { border-collapse: collapse; width: 100%; margin: .75rem 0 }
th, td { text-align: left; vertical-align: top; padding: .3rem .8rem .3rem 0; border-bottom: 1px solid var(--line) }
td.n { white-space: nowrap } li { margin: .4rem 0 } a { color: inherit } summary { cursor: pointer }
.box { background: var(--box); border-radius: 8px; padding: .1rem 1rem; margin: 1rem 0 }
@media print { :root { color-scheme: light; --ink: #000; --soft: #444; --page: #fff; --box: #fff; --line: #bbb; --bad: #a00; --warn: #740; --good: #060 }
  body { margin: 0; max-width: none; font-size: 11pt } section.device li, tr { break-inside: avoid } h2, h3 { break-after: avoid } }
"""
_COLOUR = {"high": "bad", "medium": "warn", "low": "soft", "note": "soft"}


def _e(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _list(items: Iterable[str]) -> str:
    return "<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>"


def _to_look_at(scan: Scan) -> list[tuple[int, str]]:
    """What deserves a look first, as (how much, HTML), the most first."""
    out = []
    for h in scan.found:
        who = f'<a href="#d{_e(h.address)}">{_e(h.name or h.address)}</a>'
        for r in h.checked.open if h.checked is not None else ():
            for f in r.checks or ():
                if f.severity in ("high", "medium"):
                    fix = f" <span class=soft>To fix it: {_e(f.fix)}</span>" if f.fix else ""
                    out.append((0 if f.severity == "high" else 2, f"<strong class={_COLOUR[f.severity]}>{_e(f.title)}</strong> on {who}, port {r.port}. "
                                f"{_e(f.text)}.{fix}"))
            for w in r.weak or ():
                if w.likely:
                    used = any(x.exploited for x in w.likely)
                    out.append((1 if used else 3, f"<strong class={'bad' if used else 'warn'}>{_e(w.product.text)}</strong> on {who}, port {r.port}: "
                                f"{_e(w.text)}. <span class=soft>{_e(w.advice)}</span>"))
    return sorted(out, key=lambda x: x[0])


def _weak_html(w: Report) -> str:
    if not w.found:
        return f"<p class=soft>{_e(w.product.text)}: {_e(w.text)}.</p>"
    rows = "".join(
        f'<tr><td class=n><a href="{_e(x.link)}" rel=noreferrer>{_e(x.cve)}</a><td class=n>{"" if x.score is None else f"{x.score:.1f}"} {_e(x.severity)}'
        f"<td class=n>{'likely' if x.sure == 'likely' else 'maybe'}<td>{_e(x.text)} <span class=soft>Who could use it: {_e(REACH[x.reach])}."
        f"{f' Fixed in {_e(x.fixed)}.' if x.fixed else ''}{f' {_e(x.why)}.' if x.why else ''}</span>"
        f"{f' <strong class=bad>Used by attackers since {_e(x.exploited)}.</strong>' if x.exploited else ''}" for x in w.found)
    return (f"<details{' open' if w.exploited else ''}><summary>{_e(w.product.text)}: {_e(w.text)}</summary><p class=soft>{_e(w.advice)}</p>"
            f"<div class=wide><table><tr><th>Number<th>Score<th>Here<th>What it is</tr>{rows}</table></div></details>")


def _device_html(h: Host) -> str:
    about = " · ".join(_e(x) for x in (h.address if h.name else "", h.what, h.mac, f"runs {h.software}" if h.software else "") if x)
    out = [f'<section class=device id="d{_e(h.address)}"><h3>{_e(h.name or h.address)}</h3><p class=soft>{about}</p>']
    if h.quiet:
        out.append("<p class=warn>It's remembered, but didn't answer: asleep, or gone.</p>")
    d = h.checked
    if d is not None:
        if d.open:
            rows = []
            for r in d.open:
                there = ", ".join(p.text for p in r.found.products) or r.found.text if r.found is not None else ""
                speaks = r.found.service if r.found is not None and r.found.service else f"usually {r.service}" if r.service else "not known"
                rows.append(f"<tr><td class=n>{r.port}/{_e(r.proto)}<td class=n>{_e(speaks)}<td>{_e(there)}</tr>")
            out.append(f"<div class=wide><table><tr><th>Port<th>Speaks<th>What's there</tr>{''.join(rows)}</table></div>")
        out.append(f"<p class=soft>{len(d.open)} open, {d.refused:,} closed, {d.unanswered:,} no answer</p>")
        seen = [f"<strong class={_COLOUR[f.severity]}>{_e(f.severity)}: {_e(f.title)}</strong> (port {r.port}). {_e(f.text)}. {_e(f.why)}"
                + (f"<br>To fix it: {_e(f.fix)}" if f.fix else "") for r in d.open for f in r.checks or ()]
        if seen:
            out.append(_list(seen))
        if d.remarks:
            out.append(_list(f"<span class=warn>{_e(x)}</span>" for x in d.remarks))
        out += [_weak_html(w) for r in d.open for w in r.weak or ()]
    return "".join(out) + "</section>"


def scan_html(scan: Scan, since: "Comparison | None" = None) -> str:
    """A scan as a web page of its own, to read, keep or print: what to look at first, what's new if ``since`` is given, and then every
    device. It has no scripts and fetches nothing."""
    reports = [w for h in scan.found if h.checked is not None for r in h.checked.open for w in r.weak or ()]
    n, ports = len(scan.hosts), sum(len(h.checked.open) for h in scan.found if h.checked is not None)
    facts = [f"{_plural(n, 'device')} among {_plural(scan.asked, 'address', 'addresses')}"]
    if scan.ports:
        facts.append(_plural(ports, "open port"))
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
           f"<title>Network scan, {_e(when(scan.started))}</title><style>{_STYLE}</style></head><body>",
           f"<h1>Network scan</h1><p class=soft>{_e(when(scan.started))} · {_e(' · '.join(facts))}"
           + ("" if scan.finished else " · stopped before the end") + "</p>"]
    if since is not None:
        out.append(f"<h2>What's new</h2><p>{_e(since.text[:1].upper() + since.text[1:])}.</p>")
        for rows, style in ((since.new, "bad"), (since.other, "soft")):
            if rows:
                out.append(_list(f"<span class={style}>{'New' if style == 'bad' else 'Changed'}:</span> {_e(c.line)}" for c in rows))
        if since.notes:
            out.append("<p class=soft>Not compared: " + _e("; ".join(since.notes)) + ".</p>")
    if scan.ports:
        first = _to_look_at(scan)
        out.append("<h2>Look at these first</h2>")
        out.append(_list(x for _, x in first) if first else
                   "<p>Nothing was seen that needs a look. That isn't proof that everything is safe.</p>")
        done = f"{_plural(len(scan.checks), 'check')} of what's open" if scan.checks else ""
        out.append("<p class=soft>" + ("It includes " + done if done else "Checks of what's open weren't done (hearthglyph scan --check all does them)") + ".</p>")
    out.append("<h2>Devices</h2>")
    out += [_device_html(h) for h in scan.found]
    if scan.notes:
        out.append("<h2>Notes</h2>" + _list(_e(x) for x in scan.notes))
    out.append("<div class=box><p class=soft>Names and versions are what the devices say about themselves. A published weakness that matches a version isn't "
               "proof that it can be used, and finding none isn't proof that something is safe. This page says a lot about a network: keep it to yourself.</p>")
    if reports:
        date = max((w.date for w in reports), default="")
        out.append(f"<p class=soft>Weaknesses are from the list of {_e(date)}. {_e(NOTICE)} CVE is a registered trademark of The MITRE Corporation.</p>")
    out.append("<p class=soft>Made by hearthglyph scan.</p></div></body></html>")
    return "\n".join(out) + "\n"
