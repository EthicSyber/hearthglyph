"""The firewall's log: what was stopped, by which rule, and the rule that would let it in.

It reads what each firewall writes, and tells them apart by itself:

- Linux: the kernel's lines (``IN=eth0 OUT= SRC=192.0.2.7 ... PROTO=TCP DPT=23``), as ``journalctl -k``, ``dmesg``, ``/var/log/kern.log`` and
  ``ufw.log`` have them
- Windows: ``pfirewall.log``
- macOS: what pf hands to ``pflog0``, live or saved with ``tcpdump -w``, and the lines ``tcpdump -n -e`` prints. Nothing keeps it otherwise

A firewall only logs what it's told to. In a rule file that's the word ``log``: ``block in tcp 23 log``, ``default in block log``.

::

    for x in together(read_log(path)):
        print(x.count, x.last.text, x.last.rule)
        print(suggest(x.last))                  # allow in tcp 8080 from 192.0.2.7
"""
from __future__ import annotations

import datetime as _dt
import io
import ipaddress
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time as _time
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

from .allowed import Connection, Here, decide
from .firewall import Firewall, FirewallError, Runner, _run
from .pcap import Packet, PcapError, decode, packets
from .ports import service_name

__all__ = ["LogEntry", "Together", "read_log", "parse_log", "read_this_log", "follow_log", "together", "seldom", "suggest", "which_rule"]

_PFLOG = 117
_MOST = 200_000                                                        # lines kept
_VERDICTS = ((r"\b(block|blk|drop|dropped|deny|denied|reject|refuse|invalid)", "block"), (r"\b(allow|accept|pass)", "allow"))


@dataclass
class LogEntry:
    """One line of a log. ``verdict`` is ``allow``, ``block``, ``refuse``, or empty if the line doesn't say, and ``rule`` is what the log says
    decided it, if it does. ``when`` is the time as it was written, as ``2026-12-30 10:00:00`` where it can be. ``part_way`` is for a TCP packet
    that doesn't begin a connection: most often one that was open already when the rules went in, which the firewall doesn't know."""
    when: str = ""
    verdict: str = ""
    direction: str = ""                                                # in, out, forward, or empty if it isn't said
    proto: str = ""
    source: str = ""
    sport: int = 0
    destination: str = ""
    dport: int = 0
    interface: str = ""
    rule: str = ""
    ping: bool = False
    raw: str = ""
    part_way: bool = False

    @property
    def text(self) -> str:
        """What it was, in plain words."""
        way = {"in": "coming in", "out": "going out", "forward": "passing through"}.get(self.direction, "")
        what = "a ping" if self.ping else self.proto.upper()
        name = service_name(self.dport, self.proto) if self.proto in ("tcp", "udp") and self.dport else ""
        port = f" to port {self.dport}" + (f" ({name})" if name else "") if self.dport else ""
        ends = f" from {self.source}{port}" if self.direction == "in" else f" to {self.destination}{port.replace(' to port', ' port')}" if self.direction == "out" else (
            f" from {self.source} to {self.destination}{port.replace(' to port', ' port')}")
        return " ".join(x for x in (way, what) if x) + ends + (", part way through a connection" if self.part_way else "")

    def to_dict(self) -> dict[str, Any]:
        return {f.name: v for f in fields(self) if (v := getattr(self, f.name))}


@dataclass
class Together:
    """The same thing stopped again and again: ``count`` times, between ``first`` and ``last``."""
    first: LogEntry
    last: LogEntry
    count: int = 1

    def to_dict(self) -> dict[str, Any]:
        out = self.last.to_dict()
        out.pop("raw", None)
        out.pop("sport", None)
        return {"count": self.count, "first": self.first.when, "last": self.last.when, **{k: v for k, v in out.items() if k != "when"}, "text": self.last.text,
                "to_allow_it": suggest(self.last)}


def _part_way(proto: str, flags: str) -> bool:
    """Whether a TCP packet's flags (as letters: S, A, F...) say it's not the one that begins a connection. No if they aren't known."""
    return proto == "tcp" and bool(flags) and ("S" not in flags or "A" in flags)


# ----------------------------------------------------------------------- Linux
_KERNEL = re.compile(r"\bIN=(\S*) OUT=(\S*) (.*)")
_OURS = re.compile(r"hearthglyph (allow|block|refuse) \[(.*)\] ?$")


def _when(line: str, today: _dt.date) -> str:
    m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)", line)
    if m:
        return f"{m[1]} {m[2]}"
    m = re.match(r"([A-Z][a-z]{2}) +(\d+) (\d\d:\d\d:\d\d)", line)      # no year: the last time it was that day
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    if m and m[1] in months:
        try:
            for year in range(today.year, today.year - 9, -1):
                if (year, months.index(m[1]) + 1, int(m[2])) <= (today + _dt.timedelta(1)).timetuple()[:3]:
                    return f"{_dt.date(year, months.index(m[1]) + 1, int(m[2]))} {m[3]}"
        except ValueError:
            pass
    m = re.match(r"\[ *(\d+\.\d+)\]", line)
    return f"{m[1]} s after starting" if m else ""


def _kernel(line: str, today: _dt.date) -> LogEntry | None:
    m = _KERNEL.search(line)
    if not m:
        return None
    outer = m[3].split(" [", 1)[0]                                     # an ICMP error has the packet it's about in brackets
    got = dict(re.findall(r"\b(\w{1,32})=(\S*)", outer))
    if "SRC" not in got or "DST" not in got:
        return None
    before = re.sub(r"^.*?\bkernel: *|^\d{4}-\d\d-\d\dT\S+ ", "", re.sub(r"\[ *\d+\.\d+\] ", "", line[:m.start()], count=1))
    ours = _OURS.search(before)
    verdict = ours[1] if ours else next((v for words, v in _VERDICTS if re.search(words, before, re.I)), "")
    proto = {"icmpv6": "icmp", "1": "icmp", "58": "icmp", "6": "tcp", "17": "udp"}.get(got.get("PROTO", "").lower(), got.get("PROTO", "").lower())
    try:
        source, destination = (str(ipaddress.ip_address(got[x])) for x in ("SRC", "DST"))
        sport, dport = int(got.get("SPT") or 0), int(got.get("DPT") or 0)
    except ValueError:
        return None
    return LogEntry(_when(line, today), verdict, "forward" if m[1] and m[2] else "in" if m[1] else "out" if m[2] else "", proto, source, sport, destination, dport,
                    m[1] or m[2], ours[2] if ours else before.strip(" :-[]"), proto == "icmp" and got.get("TYPE") in ("8", "128"), line,
                    _part_way(proto, "".join(x[0] for x in ("SYN", "ACK", "FIN", "RST", "PSH") if re.search(rf" {x}\b(?!=)", outer))))


# --------------------------------------------------------------------- Windows
class _WindowsLog:
    """pfirewall.log: its first lines say which column is which."""

    def __init__(self) -> None:
        self.names: list[str] = []

    def line(self, line: str) -> LogEntry | None:
        if line.lower().startswith("#fields:"):
            self.names = line[8:].lower().split()
            return None
        cells = line.split()
        if not self.names or line.startswith("#") or len(cells) < 8:
            return None
        got = {k: "" if v == "-" else v for k, v in zip(self.names, cells)}
        verdict = {"drop": "block", "allow": "allow"}.get(got.get("action", "").lower())
        if verdict is None:                                            # INFO-EVENTS-LOST and the like
            return None
        proto = {"icmpv6": "icmp", "1": "icmp", "58": "icmp", "6": "tcp", "17": "udp"}.get(got.get("protocol", "").lower(), got.get("protocol", "").lower())
        way = {"receive": "in", "send": "out", "forward": "forward"}.get(got.get("path", "").lower(), "")
        try:
            return LogEntry(f"{got['date']} {got['time']}", verdict, way, proto, str(ipaddress.ip_address(got["src-ip"].partition("%")[0])), int(got.get("src-port") or 0),
                            str(ipaddress.ip_address(got["dst-ip"].partition("%")[0])), int(got.get("dst-port") or 0),
                            ping=proto == "icmp" and got.get("icmptype") in ("8", "128"), raw=line, part_way=_part_way(proto, got.get("tcpflags", "").strip("0")))
        except (KeyError, ValueError):
            return None


# ----------------------------------------------------------------------- macOS
def _pflog(p: Packet, names: Sequence[str]) -> LogEntry | None:
    """A packet from pflog0: pf's own words about it come before the packet."""
    data = p.data
    if len(data) < 48 or data[0] < 45 or len(data) < data[0]:
        return None
    long = (data[0] + 3) & ~3
    way = data[60] if data[0] >= 61 else 0
    interface, anchor = (x.split(b"\0")[0].decode("ascii", "replace") for x in (data[4:20], data[20:36]))
    number, inside = struct.unpack("!II", data[36:44])
    verdict = {0: "allow", 1: "block"}.get(data[2], "")
    if not verdict:
        return None
    if anchor == "hearthglyph" and inside < len(names):
        rule = names[inside]
    else:
        rule = f"rule {inside} of {anchor}" if inside != 0xFFFFFFFF and anchor else f"rule {number}"
    d = decode(Packet(p.t, data[long:], 101, p.length))
    if not d.src:
        return None
    when = _dt.datetime.fromtimestamp(p.t).strftime("%Y-%m-%d %H:%M:%S")
    kind = data[long:]
    ping = d.proto == "icmp" and kind[(kind[0] & 15) * 4:][:1] == b"\x08" or d.proto == "icmpv6" and kind[40:41] == b"\x80"
    return LogEntry(when, verdict, {1: "in", 2: "out"}.get(way, ""), "icmp" if d.proto == "icmpv6" else d.proto, d.src, d.sport, d.dst, d.dport, interface, rule, ping, part_way=_part_way(d.proto, d.flags))


_TCPDUMP = re.compile(r"rule (\S+?)/\S*: (block|pass) (in|out) on (\S+?): (?:IP6? )?(\S+) > (\S+?): (.*)")


def _tcpdump(line: str) -> LogEntry | None:
    """A line that ``tcpdump -n -e -tttt -i pflog0`` prints."""
    m = _TCPDUMP.search(line)
    if not m:
        return None
    ends = []
    for x in (m[5], m[6]):
        try:
            ends.append((str(ipaddress.ip_address(x)), 0))
        except ValueError:
            address, _, port = x.rpartition(".")
            try:
                ends.append((str(ipaddress.ip_address(address)), int(port)))
            except ValueError:
                return None
    rest = m[7]
    proto = "tcp" if rest.startswith("Flags") or " win " in rest else "icmp" if "ICMP" in rest or "icmp" in rest else "udp" if ends[1][1] else ""
    t = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line)
    return LogEntry(t[1] if t else "", "block" if m[2] == "block" else "allow", m[3], proto, *ends[0], *ends[1], m[4], f"rule {m[1]}", "echo request" in rest, line,
                    _part_way(proto, flags[1].replace(".", "A") if (flags := re.match(r"Flags \[([^\]]*)\]", rest)) else ""))


# --------------------------------------------------------------------- reading
def _reader(today: _dt.date | None = None) -> Callable[[str], LogEntry | None]:
    """What reads a line of any of them."""
    windows = _WindowsLog()
    day = today or _dt.date.today()

    def read(line: str) -> LogEntry | None:
        line = line.rstrip("\r\n")
        if windows.names or line[:8].lower() == "#fields:":
            return windows.line(line)
        return (_kernel(line, day) if " OUT=" in line else _tcpdump(line) if " > " in line else None)
    return read


def parse_log(data: "bytes | str", names: Sequence[str] = (), today: _dt.date | None = None) -> list[LogEntry]:
    """What a log says, in order. Lines that aren't about the firewall are passed over.

    :param names: the names of hearthglyph's own rules in pf, in their order there

    :raises FirewallError: there's nothing about a firewall in it
    """
    raw = data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data
    if raw[:4] in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d", b"\x0a\x0d\x0d\x0a"):
        try:
            got = [x for p in packets(io.BytesIO(raw)) if p.linktype == _PFLOG and (x := _pflog(p, names)) is not None]
        except PcapError as e:
            raise FirewallError(e.message) from None
        if not got:
            raise FirewallError("that capture has nothing from pf's log in it", hint="it's captured on pflog0")
        return got
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace").lstrip("\ufeff")
    read = _reader(today)
    got = [x for line in text.splitlines() if (x := read(line)) is not None]
    if not got and "#fields:" not in text[:2000].lower():
        raise FirewallError("there's nothing from a firewall in that log",
                            hint="it reads the Linux kernel's log, Windows' pfirewall.log, and what tcpdump saves from pflog0")
    return got[-_MOST:]


def read_log(path: "str | os.PathLike[str]") -> list[LogEntry]:
    """Read a log from a file (see :func:`parse_log`).

    :raises FirewallError: it can't be read, or there's nothing about a firewall in it
    """
    try:
        return parse_log(Path(path).read_bytes())
    except OSError as e:
        raise FirewallError(f"can't read {path}: {e.strerror or e}") from None


_HOW = "a firewall only logs what it's told to: put log on a line of a rule file (default in block log), and use --apply"
_LINUX = ("/var/log/ufw.log", "/var/log/kern.log", "/var/log/messages", "/var/log/syslog")


def _windows_log(run: Runner) -> tuple[Path, bool]:
    """Where Windows writes it, and whether it's told to."""
    code, out, err = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          'Get-NetFirewallProfile | ForEach-Object { "$($_.LogBlocked)|$($_.LogFileName)" }'])
    rows = [x.strip().split("|", 1) for x in out.splitlines() if "|" in x]
    if code != 0 or not rows:
        raise FirewallError(f"Windows couldn't be asked where its log is: {err.strip()[:200]}")
    row = next((r for r in rows if r[0] == "True"), rows[0])
    name = re.sub("%systemroot%", lambda _m: os.environ.get("SystemRoot", r"C:\Windows"), row[1], flags=re.I)
    return Path(os.path.expandvars(name)), row[0] == "True"


def read_this_log(run: Runner = _run, system: str = "") -> list[LogEntry]:
    """What this computer's log has. macOS keeps none, so there it can only be followed (:func:`follow_log`).

    :raises FirewallError: there's none, or it needs an administrator
    """
    system = system or sys.platform
    if system == "win32":
        path, on = _windows_log(run)
        try:
            return parse_log(path.read_bytes())
        except FileNotFoundError:
            raise FirewallError("Windows hasn't written a log yet" if on else "Windows isn't writing a log", hint=_HOW) from None
        except OSError as e:
            raise FirewallError(f"{path} can't be read: {e.strerror or e}", hint="it needs a terminal run as administrator") from None
    if system == "darwin":
        raise FirewallError("macOS keeps no log of what pf stops", hint="--follow shows it as it happens. " + _HOW)
    code, out, _err = run(["journalctl", "-k", "-o", "short-iso", "--no-pager", "-n", "50000"])
    found: list[str] = [out] if code == 0 else []
    denied = False
    for name in _LINUX:
        if found and " OUT=" in found[-1]:
            break
        try:
            found.append(Path(name).read_bytes()[-30_000_000:].decode("utf-8", "replace"))
        except PermissionError:
            denied = True
        except OSError:
            continue
    if not found or " OUT=" not in found[-1]:
        code, out, _err = run(["dmesg", "--time-format", "iso"])
        if code != 0:                                                  # an older or a smaller one
            code, out, _err = run(["dmesg"])
        denied = denied or code != 0
        found.append(out)
    if " OUT=" not in found[-1]:
        raise FirewallError("there's nothing from the firewall in the log", hint="use sudo: not all of it could be read" if denied else _HOW)
    return parse_log(found[-1])


# ------------------------------------------------------------------- as it happens
def _tail(path: Path, stop: Callable[[], bool]) -> Iterator[LogEntry]:
    """What's added to a file, from now on. If it's started afresh, from its beginning."""
    read = _reader()
    try:
        f = path.open("rb")
    except OSError as e:
        raise FirewallError(f"{path} can't be read: {e.strerror or e}", hint="it needs an administrator" if isinstance(e, PermissionError) else _HOW) from None
    try:
        for line in f.read(4096).splitlines():
            if line[:8].lower() == b"#fields:":
                read(line.decode("utf-8", "replace"))
        f.seek(0, os.SEEK_END)
        rest = b""
        while not stop():
            got = f.read(1 << 20)
            if not got:
                try:
                    if path.stat().st_size < f.tell() or not os.path.samestat(path.stat(), os.fstat(f.fileno())):
                        new = path.open("rb")
                        f.close()
                        f, rest = new, b""
                        continue
                except OSError:
                    pass                                               # between two files: it'll be there in a moment
                _time.sleep(0.3)
                continue
            *lines, rest = (rest + got).split(b"\n")
            for line in lines:
                x = read(line.decode("utf-8", "replace"))
                if x is not None:
                    yield x
    finally:
        f.close()


def _printed(command: Sequence[str], stop: Callable[[], bool]) -> Iterator[LogEntry]:
    """What a program prints, as it prints it."""
    read = _reader()
    try:
        child = subprocess.Popen(list(command), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        raise FirewallError(f"{command[0]} couldn't be started: {e}") from None
    lines: "queue.Queue[str | None]" = queue.Queue()

    def listen() -> None:
        assert child.stdout is not None
        for line in child.stdout:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=listen, daemon=True).start()
    try:
        while not stop():
            try:
                line = lines.get(timeout=0.3)
            except queue.Empty:
                continue
            if line is None:
                return
            x = read(line)
            if x is not None:
                yield x
    finally:
        child.terminate()
        child.wait()


def _pf_names(run: Runner) -> list[str]:
    """hearthglyph's own rules in pf, in order: each by its name, or as pf writes it."""
    code, out, _err = run(["/sbin/pfctl", "-a", "com.apple/hearthglyph", "-s", "rules"])
    lines = [x.strip() for x in out.splitlines() if re.match(r"\s*(pass|block)\b", x)] if code == 0 else []
    return [m[1] if (m := re.search(r'label "([^"]*)"', x)) else x for x in lines]


class _Names:
    """The names of hearthglyph's own rules in pf, read again when something is logged: the rules may have gone in, or changed, since."""

    def __init__(self, run: Runner) -> None:
        self.run = run
        self.names: list[str] = []
        self.read = float("-inf")

    def now(self) -> list[str]:
        if _time.monotonic() - self.read > 2:
            self.names = _pf_names(self.run)
            self.read = _time.monotonic()
        return self.names


def follow_log(stop: Callable[[], bool] = lambda: False, run: Runner = _run, system: str = "") -> Iterator[LogEntry]:
    """What's logged from now on, as it happens, until ``stop()`` says so.

    :raises FirewallError: it can't be followed here, or it needs an administrator
    """
    system = system or sys.platform
    if system == "win32":
        path, on = _windows_log(run)
        if not on:
            raise FirewallError("Windows isn't writing a log", hint=_HOW)
        yield from _tail(path, stop)
    elif system == "darwin":
        from .capture import CaptureError, capture
        run(["/sbin/ifconfig", "pflog0", "create"])                    # pf hands what it logs to this. If it's there already, that's fine
        names = _Names(run)
        try:
            for p in capture("pflog0", stop=stop):
                x = _pflog(p, names.now())
                if x is not None:
                    yield x
        except CaptureError as e:
            raise FirewallError(e.message, hint=e.hint) from None
    else:
        code, out, _err = run(["journalctl", "-k", "-n", "1", "--no-pager"])
        if code == 0 and out.strip() and "No entries" not in out:
            yield from _printed(["journalctl", "-k", "-f", "-n", "0", "-o", "short-iso"], stop)
            return
        path = next((Path(x) for x in _LINUX if os.path.exists(x)), None)
        if path is not None:
            yield from _tail(path, stop)
        elif run(["dmesg", "--time-format", "iso"])[0] == 0:
            yield from _printed(["dmesg", "--follow-new", "--time-format", "iso"], stop)
        else:
            raise FirewallError("there's no log here that can be followed", hint="it looks for journalctl, /var/log/kern.log and dmesg, and needs sudo")


# -------------------------------------------------------------------- what to make of it
def together(entries: Iterable[LogEntry]) -> list[Together]:
    """The same thing again and again as one, the most often first: only the port it came from may differ. What's part way through a
    connection comes last, since it's seldom what you're looking for."""
    out: dict[Any, Together] = {}
    for x in entries:
        key = _same(x)
        if key in out:
            out[key].last = x
            out[key].count += 1
        else:
            out[key] = Together(x, x)
    return sorted(out.values(), key=lambda t: (t.last.part_way, -t.count))


def _same(x: LogEntry) -> tuple[Any, ...]:
    return x.verdict, x.direction, x.proto, x.ping, x.source, x.destination, x.dport, x.rule, x.part_way


def seldom(entries: Iterable[LogEntry], clock: Callable[[], float] = _time.monotonic) -> Iterator[tuple[LogEntry, int]]:
    """Entries as they come, without the same thing over and over: each with how many times it's been seen. It's given the first time, the 10th,
    the 100th and so on, and as if it were new when there's been none for a minute."""
    seen: dict[Any, tuple[int, float]] = {}
    for x in entries:
        now, key = clock(), _same(x)
        count, last = seen.get(key, (0, now))
        count = 1 if now - last > 60 else count + 1
        if len(seen) > 10_000:
            seen.clear()
        seen[key] = (count, now)
        if str(count).strip("0") == "1":
            yield x, count


def suggest(x: LogEntry, action: str = "allow", near: bool = False) -> str:
    """A line for a rule file about just this: ``allow in tcp 8080 from 192.0.2.7``. Empty if a rule file can't say it.

    :param near: for everyone on the networks this computer is on, not only that address
    """
    if x.direction not in ("in", "out") or x.proto not in ("tcp", "udp") and not x.ping or x.proto in ("tcp", "udp") and not x.dport:
        return ""
    if x.part_way:                                                     # it's an answer to somewhere, not something to let in
        return ""
    who = "local" if near else x.source if x.direction == "in" else x.destination
    return f"{action} {x.direction} {'ping' if x.ping else f'{x.proto} {x.dport}'} {'from' if x.direction == 'in' else 'to'} {who}"


def which_rule(x: LogEntry, walls: Sequence[Firewall], here: Here | None = None) -> str:
    """What decided it: what the log says, or else what the rules here now would do with it, worked out."""
    if x.rule:
        return x.rule
    if x.direction not in ("in", "out") or x.proto not in ("tcp", "udp") and not x.ping:
        return ""
    c = Connection(x.direction, x.proto, None if x.ping else x.dport, x.source, x.destination)
    for w in walls:
        if w.problem or w.on is None:
            continue
        a = decide(w, c, here or Here())
        if a.verdict in ("block", "refuse") and x.verdict != "allow" or a.verdict == x.verdict == "allow":
            r = a.ways[-1].rule
            return (r.name or r.text) if r is not None else a.ways[-1].why.rstrip(".")
    return ""
