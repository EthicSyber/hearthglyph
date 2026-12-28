"""What's worth a look in a capture: a network in trouble (packets sent again, connections that are slow,
refused or never answered, lookups that fail) and things that could be someone up to no good (scans,
traffic that calls home on the clock, passwords sent in the open, two devices claiming one address).

::

    cap = read("capture.pcapng")
    for f in cap.findings:                           # the most serious first
        print(f.level, f.title)
        print("   ", f.why)

Each :class:`Finding` says what was seen, and what it could mean: the innocent reasons as well, because
most have one. Nothing here acts on what it finds. :class:`Limits` holds the thresholds.
"""
from __future__ import annotations

import ipaddress
import re
from collections import Counter
from dataclasses import dataclass, field
from statistics import median
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from .decoders import Device, Handshake
    from .pcap import Decoded, Packet

__all__ = ["Finding", "Limits", "Expert", "regular", "LEVELS"]

#: How serious a finding is, most first
LEVELS = ("problem", "warning", "note")


@dataclass(frozen=True)
class Finding:
    """Something worth a look. ``kind`` is a short name for the check; ``who`` and ``where`` are the addresses
    it's about; ``t`` is when it was first seen and ``count`` how many times."""
    level: str
    kind: str
    title: str
    why: str
    who: str = ""
    where: str = ""
    t: float = 0.0
    count: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "t": round(self.t, 6)}


@dataclass(frozen=True)
class Limits:
    """How much is too much. Times are in seconds."""
    resent: int = 5                  # packets sent again in one conversation, and their share of it
    resent_share: float = 0.02
    full: int = 3                    # times one side had no room for more
    slow_connect: float = 0.5
    slow_lookup: float = 0.5
    patience: float = 3.0            # how long an answer may take before it counts as none
    scan: int = 15                   # ports on one host, or hosts on one port, within scan_seconds
    scan_seconds: float = 300.0
    scan_failed: float = 0.5         # the share of them that weren't answered, or were refused
    arp_sweep: int = 40              # addresses asked for within a minute
    beats: int = 8                   # contacts before it can be called regular
    beat_least: float = 5.0          # the shortest time between them
    beat_spread: float = 0.15        # how far they may stray, as a share of that time
    missing_names: int = 20          # different names that don't exist, asked for by one device
    long_names: int = 50             # different long names under one domain
    long_name: int = 30              # letters before the domain, on average


_TALKS = 8192
_SOURCES = 1024
_PER_SOURCE = 4096
_TRIES = 100_000                   # enough to count every port of one computer
_PAIRS = 4096
#: Services that keep time by design
_CLOCKED = {53, 67, 68, 123, 137, 138, 1900, 5353, 5355}
_OPEN_FORM = re.compile(rb"(?:^|&)(?:pass|passwd|password|pwd)=[^&]", re.I)
_IMAP = re.compile(rb"\S{1,20} LOGIN \S", re.I)


def _later(a: int, b: int) -> int:
    """How far one sequence number is past another, allowing for them wrapping round."""
    return (a - b + 0x80000000 & 0xFFFFFFFF) - 0x80000000


class _Way:
    """One side of a TCP conversation: how far it has got, and what it sent out of turn."""
    __slots__ = ("next", "holes", "last", "sent", "resent", "late", "copies", "full", "first_resent", "first_full")

    def __init__(self) -> None:
        self.next: int | None = None
        self.holes: list[tuple[int, int, float]] = []              # from, to, when it was skipped
        self.last = (-1, -1, 0.0)
        self.sent = self.resent = self.late = self.copies = self.full = 0
        self.first_resent = self.first_full = 0.0

    def data(self, t: float, seq: int, size: int) -> None:
        end = seq + size & 0xFFFFFFFF
        if self.next is None:
            self.next = seq
        ahead = _later(seq, self.next)
        if ahead < 0 and size <= 1 and ahead == -1:
            return                                   # a nudge to see if the other side is there
        self.sent += 1
        if ahead >= 0:
            if ahead and len(self.holes) < 16:
                self.holes.append((self.next, seq, t))
            self.next = end
        elif self.last[:2] == (seq, size) and 0 <= t - self.last[2] < 0.0005:
            self.copies += 1                         # too soon to be sent again: captured twice
        else:
            for i, (a, b, when) in enumerate(self.holes):
                if _later(seq, a) >= 0 and _later(b, end) >= 0:
                    parts = [(x, y, when) for x, y in ((a, seq), (end, b)) if x != y]
                    self.holes[i:i + 1] = parts
                    if t - when < 0.003:
                        self.late += 1               # overtaken on the way
                    else:
                        self._again(t)
                    break
            else:
                self._again(t)
            if _later(end, self.next) > 0:
                self.next = end
        self.last = (seq, size, t)

    def _again(self, t: float) -> None:
        self.resent += 1
        self.first_resent = self.first_resent or t


class _Talk:
    __slots__ = ("a", "b", "syn", "asked", "ways", "slow")

    def __init__(self, a: str, b: str):
        self.a, self.b = a, b
        self.syn: int | None = None
        self.asked = 0.0
        self.ways = (_Way(), _Way())
        self.slow = 0.0


@dataclass
class _Try:
    """A device trying to connect to one port."""
    first: float
    last: float
    count: int = 1
    state: str = ""                  # "", open or refused


@dataclass
class _Lookups:
    asked: int = 0
    slow: int = 0
    slowest: float = 0.0
    failed: int = 0
    first: float = 0.0
    lost: int = 0


@dataclass
class _Tally:
    """Different things, counted without keeping them all."""
    first: float
    seen: set = field(default_factory=set)
    size: int = 0

    def add(self, x: str, most: int = 1000) -> None:
        if len(self.seen) < most and x not in self.seen:
            self.seen.add(x)
            self.size += len(x)


def _room(d: dict, most: int) -> None:
    while len(d) >= most:
        d.pop(next(iter(d)))


def regular(times: list[float], limits: Limits = Limits()) -> tuple[float, float] | None:
    """Whether some times keep to a beat: ``(seconds between them, how far they stray)``, or None. A few missed
    or extra ones don't matter."""
    gaps = [b - a for a, b in zip(times, times[1:])]
    if len(times) < limits.beats:
        return None
    beat = median(gaps)
    if beat < limits.beat_least:
        return None
    near = [abs(g - beat) for g in gaps if abs(g - beat) <= beat * limits.beat_spread]
    return (beat, max(near)) if len(near) >= 0.8 * len(gaps) else None


class Expert:
    """Watches packets go by, one at a time, and says what's worth a look (:meth:`findings`). It keeps to a
    fixed amount of memory however long the capture is."""

    def __init__(self, limits: Limits = Limits()):
        self.limits = limits
        self.names: dict[str, str] = {}              # what an address was called when it was looked up
        self._talks: dict[tuple[str, str], _Talk] = {}
        self._over: list[_Talk] = []                 # finished ones with something to say
        self._sent = self._resent = self._copies = 0
        self._tries: dict[str, dict[tuple[str, int], _Try]] = {}
        self._trying = 0                             # how many of those there are
        self._heard = False                          # whether any TCP but first packets has been seen
        self._odd: dict[tuple[str, str, str], list] = {}
        self._beats: dict[tuple[str, str, int, str], list[float]] = {}
        self._asks: dict[tuple[str, str, int, int], float] = {}
        self._servers: dict[str, _Lookups] = {}
        self._missing: dict[str, _Tally] = {}
        self._long: dict[tuple[str, str], _Tally] = {}
        self._claims: dict[str, dict[str, float]] = {}
        self._arps: dict[str, list[tuple[float, str]]] = {}
        self._givers: dict[str, float] = {}
        self._open: dict[tuple[str, str, str], list] = {}

    # ---------------------------------------------------------------- watching
    def add(self, p: "Packet", d: "Decoded", src: str, dst: str, started: str) -> None:
        """Look at a whole packet between two ends (``address:port``), in a flow that ``started`` began."""
        if d.proto == "tcp":
            self._tcp(p.t, d, src, dst)
        elif d.proto == "arp":
            self._arp(p, d)
            return
        elif d.proto == "udp" and d.sport == 67 and d.dport in (67, 68):
            from .decoders import dhcp
            m = dhcp(d.payload)
            if m is not None and m.kind in ("offer", "ack") and m.server and len(self._givers) < 64:
                self._givers.setdefault(m.server, p.t)
        if src == started and (d.payload or d.flags == "S") and d.proto in ("tcp", "udp") and d.dport not in _CLOCKED:
            key = (d.src, d.dst, d.dport, d.proto)
            beats = self._beats.get(key)
            if beats is None:
                _room(self._beats, _PAIRS)
                self._beats[key] = [p.t]
            elif p.t - beats[-1] > 2.0:              # a burst is one contact
                beats.append(p.t)
                if len(beats) > 500:
                    del beats[:100]

    def _tcp(self, t: float, d: "Decoded", src: str, dst: str) -> None:
        fl = d.flags
        if "S" in fl and "F" in fl or fl in ("", "F", "FPU"):
            name = {"": "no flags at all", "F": "only FIN", "FPU": "FIN, PSH and URG"}.get(fl, "SYN and FIN together")
            self._note(self._odd, (d.src, d.dst, name), t)
            return
        key = (src, dst) if (src, dst) in self._talks else (dst, src)
        talk = self._talks.get(key)
        if fl == "S":
            again = talk is not None and talk.syn == d.seq and talk.a == src
            if not again:
                if talk is not None:
                    self._finish(self._talks.pop(key))
                talk = self._begin(src, dst)
                talk.syn, talk.asked = d.seq, t
            self._try(t, d, again)
        elif talk is None:
            talk = self._begin(src, dst)
        way = talk.ways[0 if talk.a == src else 1]
        self._heard = self._heard or fl != "S"
        if "S" in fl:
            way.next = d.seq + 1 & 0xFFFFFFFF
            if "A" in fl:
                tried = self._tries.get(d.dst, {}).get((d.src, d.sport))
                if tried is not None:
                    tried.state = "open"
                if talk.asked and talk.a == dst and not talk.slow:
                    talk.slow = max(1e-9, t - talk.asked)
        elif "R" in fl:
            tried = self._tries.get(d.dst, {}).get((d.src, d.sport))
            if tried is not None and not tried.state:
                tried.state = "refused"
        else:
            if talk.a == src and talk.syn is not None:
                tried = self._tries.get(d.src, {}).get((d.dst, d.dport))
                if tried is not None and not tried.state:
                    tried.state = "open"             # it carried on, so it was answered, seen or not
            if not d.window and "F" not in fl:
                way.full += 1
                way.first_full = way.first_full or t
            if d.size:
                way.data(t, d.seq, d.size)
                self._password(t, d)

    def _begin(self, a: str, b: str) -> _Talk:
        while len(self._talks) >= _TALKS:
            self._finish(self._talks.pop(next(iter(self._talks))))
        talk = self._talks[a, b] = _Talk(a, b)
        return talk

    def _finish(self, talk: _Talk) -> None:
        for w in talk.ways:
            self._sent += w.sent
            self._resent += w.resent
            self._copies += w.copies
        if len(self._over) < 2000 and (talk.slow > self.limits.slow_connect or
                                       any(w.resent >= self.limits.resent or w.full >= self.limits.full for w in talk.ways)):
            self._over.append(talk)

    def _try(self, t: float, d: "Decoded", again: bool) -> None:
        tries = self._tries.get(d.src)
        if tries is None:
            if len(self._tries) >= _SOURCES:
                self._trying -= len(self._tries.pop(next(iter(self._tries))))
            tries = self._tries[d.src] = {}
        x = tries.get((d.dst, d.dport))
        if x is None:
            if self._trying >= _TRIES:               # the oldest go: another device's first, then its own
                oldest = next(iter(self._tries))
                if oldest != d.src:
                    self._trying -= len(self._tries.pop(oldest))
                else:
                    del tries[next(iter(tries))]
                    self._trying -= 1
            tries[d.dst, d.dport] = _Try(t, t)
            self._trying += 1
        else:
            x.last, x.count = t, x.count + 1
            if not again and x.state == "refused":
                x.state = ""

    @staticmethod
    def _note(where: dict, key: tuple, t: float, most: int = 1000) -> None:
        x = where.get(key)
        if x is not None:
            x[1] += 1
        elif len(where) < most:
            where[key] = [t, 1]

    def _password(self, t: float, d: "Decoded") -> None:
        pl = d.payload
        how = ""
        if d.dport == 23:
            how = "Telnet"
        elif d.dport == 21 and pl[:5].upper() == b"PASS ":
            how = "FTP"
        elif d.dport == 110 and pl[:5].upper() == b"PASS ":
            how = "POP3 mail"
        elif d.dport == 143 and _IMAP.match(pl):
            how = "IMAP mail"
        elif d.dport in (25, 587) and pl[:10].upper() in (b"AUTH PLAIN", b"AUTH LOGIN"):
            how = "SMTP mail"
        elif pl[:4] in (b"GET ", b"POST", b"PUT ", b"HEAD", b"DELE", b"PATC") and b" HTTP/1." in pl[:4096]:
            head, _, body = pl.partition(b"\r\n\r\n")
            low = head.lower()
            if b"\r\nauthorization: basic " in low:
                how = "HTTP"
            elif b"x-www-form-urlencoded" in low and _OPEN_FORM.search(body):
                how = "a web form"
        if how and not ipaddress.ip_address(d.dst).is_loopback:
            self._note(self._open, (d.src, _at(d.dst, d.dport), how), t)

    def _arp(self, p: "Packet", d: "Decoded") -> None:
        from .decoders import _mac_of
        mac = _mac_of(p, arp=True)
        if mac and d.src != "0.0.0.0":
            if d.src not in self._claims:
                _room(self._claims, _PAIRS)
            owners = self._claims.setdefault(d.src, {})
            if len(owners) < 8:
                owners.setdefault(mac, p.t)
        if d.info.startswith("who has") and mac and d.src != d.dst:
            if mac not in self._arps:
                _room(self._arps, _SOURCES)
            asked = self._arps.setdefault(mac, [])
            if len(asked) < _PER_SOURCE:
                asked.append((p.t, d.dst))

    def dns(self, p: "Packet", d: "Decoded", message: Any) -> None:
        """Look at a DNS message that's been read."""
        from .decoders import _clean
        if not message.questions:
            return
        name = _clean(message.questions[0][0].rstrip(".").lower())
        if not message.qr:
            server = self._server(d.dst)
            key = (d.src, d.dst, d.sport, message.id)
            if key not in self._asks:
                while len(self._asks) >= _PAIRS:
                    gone = next(iter(self._asks))
                    self._server(gone[1]).lost += 1
                    del self._asks[gone]
                self._asks[key] = p.t
                server.asked += 1
                server.first = server.first or p.t
            labels = name.split(".")
            keep = 3 if len(labels) > 2 and len(labels[-1]) == 2 and len(labels[-2]) <= 3 else 2
            front = ".".join(labels[:-keep])
            if front and labels[-1] not in ("arpa", "local"):
                self._tally(self._long, (d.src, ".".join(labels[-keep:])), p.t).add(front)
            return
        asked = self._asks.pop((d.dst, d.src, d.dport, message.id), None)
        server = self._server(d.src)
        if asked is not None and p.t - asked > self.limits.slow_lookup:
            server.slow += 1
            server.slowest = max(server.slowest, p.t - asked)
        if message.rcode == 3:
            self._tally(self._missing, d.dst, p.t).add(name)
        elif message.rcode in (2, 5):
            server.failed += 1
        for r in message.answers:
            if r.type in ("A", "AAAA") and str(r.data) not in self.names:
                _room(self.names, 20_000)
                self.names[str(r.data)] = name

    def _server(self, address: str) -> _Lookups:
        if address not in self._servers:
            _room(self._servers, _SOURCES)
        return self._servers.setdefault(address, _Lookups())

    @staticmethod
    def _tally(where: dict, key: Any, t: float) -> _Tally:
        if key not in where:
            _room(where, _SOURCES)
            where[key] = _Tally(t)
        return where[key]

    # ---------------------------------------------------------------- what it says
    def findings(self, end: float, handshakes: Iterable["Handshake"] = (), devices: Iterable["Device"] = (),
                 dropped: int = 0) -> list[Finding]:
        """What's worth a look so far, the most serious first. ``end`` is the time of the last packet; the
        handshakes and devices (from a :class:`~hearthglyph.bench.decoders.Watcher`) give names and ciphers."""
        handshakes = list(handshakes)
        self._called = {a: min(x.names, key=len) for x in devices if x.names for a in x.addresses}
        self._sites = {}
        for h in handshakes:
            if h.name and h.via != "ssh":
                self._sites.setdefault(_host(h.server), h.name)
        out = [*self._scans(end), *self._security(), *self._ciphers(handshakes), *self._home(),
               *self._connections(), *self._lookups(end)]
        if dropped:
            out.append(Finding("warning", "missed", f"The capture missed {dropped:,} packet{_s(dropped)}",
                               "They came faster than they could be read, so conversations have holes and some findings here may be wrong. "
                               "A filter that keeps less helps.", count=dropped))
        return sorted(out, key=lambda f: (LEVELS.index(f.level), f.t))

    def _name(self, address: str) -> str:
        name = self._called.get(address) or self._sites.get(address) or self.names.get(address)
        return f"{address} ({name})" if name else address

    def _end(self, end: str) -> str:
        host = _host(end)
        name = self._called.get(host) or self._sites.get(host) or self.names.get(host)
        return f"{end} ({name})" if name else end

    def _scans(self, end: float) -> Iterable[Finding]:
        lim = self.limits
        for who, tries in self._tries.items():
            told: set[tuple[str, int]] = set()
            hosts: dict[str, list] = {}
            ports: dict[int, list] = {}
            failed: dict[str, list[tuple[str, int, _Try]]] = {"refused": [], "no answer": []}
            for (host, port), x in tries.items():
                state = x.state
                silent = not state and end - x.last > lim.patience
                if silent and (self._heard or x.count > 1):      # else a filter may have kept only first packets
                    state = "no answer"
                hosts.setdefault(host, []).append((x.first, port, "no answer" if silent else state))
                ports.setdefault(port, []).append((x.first, host, state))
                if state in failed:
                    failed[state].append((host, port, x))
            for host, xs in hosts.items():
                if self._crowd(xs):
                    told |= {(host, port) for _t, port, _s in xs}
                    found = sorted(port for _t, port, state in xs if state == "open")
                    yield Finding("problem", "port-scan", f"{self._name(who)} tried {len(xs):,} ports on {self._name(host)}",
                                  f"That's a port scan: looking for what's running there. {_found(found)} If it wasn't you or a tool of yours, find out "
                                  "what that computer is running.", who, host, min(xs)[0], len(xs))
            for port, xs in ports.items():
                if self._crowd(xs):
                    told |= {(host, port) for _t, host, _s in xs}
                    answered = sum(1 for x in xs if x[2] == "open")
                    yield Finding("problem", "sweep", f"{self._name(who)} tried port {port} on {len(xs):,} computers",
                                  f"That's a sweep: looking for every computer with that port open ({answered} had). Worms spread this way; so do "
                                  "network scanners and some printer and phone finders look around.", who, f"port {port}", min(xs)[0], len(xs))
            yield from self._failed(who, "refused", [x for x in failed["refused"] if x[:2] not in told])
            yield from self._failed(who, "no-answer", [x for x in failed["no answer"] if x[:2] not in told])
        for who, asked in self._arps.items():
            times = sorted(asked)
            start = 0
            for i, (t, _a) in enumerate(times):
                while t - times[start][0] > 60:
                    start += 1
                if i - start + 1 >= lim.arp_sweep and len({a for _t, a in times[start:i + 1]}) >= lim.arp_sweep:
                    n = len({a for _t, a in times})
                    owner = next((a for a, m in self._claims.items() if who in m), who)
                    yield Finding("warning", "arp-sweep", f"{self._name(owner)} asked for {n:,} addresses on the network",
                                  "It's looking for every device there is. Routers and network scanners do that, and so does something that has got in "
                                  "and is looking round.", owner, "", times[0][0], n)
                    break
        for (who, host, flags), (t, n) in self._odd.items():
            yield Finding("problem", "odd-flags", f"{self._name(who)} sent {self._name(host)} packets with {flags}",
                          "No ordinary program does that. It's a way to scan a computer while hoping not to be logged.", who, host, t, n)

    def _failed(self, who: str, kind: str, tries: list[tuple[str, int, _Try]]) -> Iterable[Finding]:
        """Connections that came to nothing: one by one, or all together when there are a lot."""
        refused = kind == "refused"
        level = "note" if refused else "warning"
        why = ("Nothing is listening on that port, or a firewall said no. It's often a program that isn't running, or an old address in "
               "someone's settings." if refused else
               "There was no answer at all. The computer is off or gone, or a firewall drops the packets without a word.")
        if len(tries) > 5:
            some = ", ".join(self._end(_at(host, port)) for host, port, _x in tries[:3])
            yield Finding(level, kind, f"{len(tries):,} places {'refused' if refused else 'never answered'} {self._name(who)}",
                          f"Such as {some}. {why}", who, "", min(x.first for *_, x in tries), len(tries))
            return
        for host, port, x in tries:
            where = _at(host, port)
            yield Finding(level, kind, f"{self._end(where)} {'refused' if refused else 'never answered'} {self._name(who)}",
                          why, who, where, x.first, x.count)

    def _crowd(self, xs: list) -> bool:
        """Whether enough different things were tried, close together, with enough of them failing."""
        lim = self.limits
        if len(xs) < lim.scan or sum(1 for x in xs if x[2] in ("refused", "no answer")) < lim.scan_failed * len(xs):
            return False
        times = sorted(x[0] for x in xs)
        return any(b - a <= lim.scan_seconds for a, b in zip(times, times[lim.scan - 1:]))

    def _security(self) -> Iterable[Finding]:
        for (who, where, how), (t, n) in self._open.items():
            what = "used Telnet with" if how == "Telnet" else "sent a password in the open to"
            yield Finding("problem", "open-password", f"{self._name(who)} {what} {self._end(where)}",
                          f"It went over {how}, which isn't encrypted, so anyone on the way can read it (it isn't shown here). Change it, and use the "
                          "encrypted kind: HTTPS, SSH, or mail over TLS.", who, where, t, n)
        for address, owners in self._claims.items():
            if len(owners) > 1:
                yield Finding("problem", "two-owners", f"{len(owners)} devices say they are {self._name(address)}",
                              f"Their hardware addresses are {', '.join(owners)}. Two devices may have been given the same address, or one is posing as "
                              "the other to read its traffic; if it's your router's address, take it seriously. Backup routers and Wi-Fi extenders "
                              "can do it honestly.", ", ".join(owners), address, max(owners.values()), len(owners))
        if len(self._givers) > 1:
            yield Finding("problem", "two-dhcp", f"{len(self._givers)} DHCP servers are giving out addresses",
                          f"They are {', '.join(map(self._name, self._givers))}. There should be one, usually the router. A second is often a router plugged in the "
                          "wrong way round, or something steering devices through itself.", ", ".join(self._givers), "",
                          max(self._givers.values()), len(self._givers))
        for (who, domain), x in self._long.items():
            if len(x.seen) >= self.limits.long_names and x.size >= self.limits.long_name * len(x.seen):
                yield Finding("warning", "long-names", f"{self._name(who)} looked up {len(x.seen):,} long names under {domain}",
                              "Data can be smuggled out inside the names of lookups, and it looks like this. Some virus checkers and spam filters do the "
                              "same thing honestly.", who, domain, x.first, len(x.seen))

    def _ciphers(self, handshakes: list["Handshake"]) -> Iterable[Finding]:
        weak: dict[tuple[str, str], list] = {}
        for h in handshakes:
            if h.via != "tls" or not h.answer:
                continue
            why = (f"TLS {h.version}".replace("TLS SSL", "SSL") if h.version in ("1.1", "1.0", "SSL 3.0") else
                   h.cipher if "RC4" in h.cipher or "3DES" in h.cipher else "")
            if why:
                weak.setdefault((h.server, why), []).append(h)
        for (server, why), hs in weak.items():
            yield Finding("warning", "weak-tls", f"{self._end(server)} chose {why}",
                          "That's old, and has known weaknesses. The server needs updating, or its settings do.", hs[0].client, server, hs[0].t, len(hs))

    def _home(self) -> Iterable[Finding]:
        for (who, host, port, proto), times in self._beats.items():
            address = ipaddress.ip_address(host)
            if address.is_multicast or host.endswith(".255"):
                continue
            found = regular(times, self.limits)
            if found is not None:
                beat, spread = found
                where = _at(host, port)
                yield Finding("note", "on-the-clock", f"{self._name(who)} contacts {self._end(where)} every {_span(beat)}",
                              f"{len(times)} times, nearly all within {_span(spread)} of the beat ({proto}). Mail, chat and update checks do that, and so does "
                              "unwanted software calling home. If you don't recognise the address, see which program it is.", who, where, times[0], len(times))

    def _connections(self) -> Iterable[Finding]:
        lim = self.limits
        slow: dict[tuple[str, str], list] = {}
        lost: dict[tuple[str, str], list] = {}       # between two computers: how many again, of how many, since when
        full: dict[tuple[str, str], list] = {}
        sent, again, copies = self._sent, self._resent, self._copies
        for w in (w for talk in self._talks.values() for w in talk.ways):
            sent, again, copies = sent + w.sent, again + w.resent, copies + w.copies
        twice = copies > 20 and copies > 0.1 * sent
        for talk in [*self._over, *self._talks.values()]:
            if talk.slow > lim.slow_connect:
                slow.setdefault((_host(talk.a), talk.b), []).append(talk)
            for i, w in enumerate(talk.ways):
                a, b = (talk.a, talk.b) if i == 0 else (talk.b, talk.a)
                ends = _host(a), _host(b)
                if w.resent >= lim.resent and w.resent >= lim.resent_share * w.sent:
                    x = lost.setdefault(ends, [0, 0, w.first_resent])
                    x[:] = x[0] + w.resent, x[1] + w.sent, min(x[2], w.first_resent)
                if w.full >= lim.full:
                    x = full.setdefault(ends, [0, w.first_full])
                    x[:] = x[0] + w.full, min(x[1], w.first_full)
        for (who, to), (n, of, t) in lost.items():
            yield Finding("warning", "resent", f"{n:,} of {of:,} packets from {self._name(who)} to {self._name(to)} were sent again",
                          "They were lost, or their answers were. Weak Wi-Fi is the usual reason, then a busy line or a bad cable; it makes "
                          "everything slow.", who, to, t, n)
        for (who, to), (n, t) in full.items():
            yield Finding("warning", "full", f"{self._name(who)} told {self._name(to)} to wait {n:,} time{_s(n)}",
                          "It had no room for more: the program there isn't reading as fast as the data comes. The network isn't what's slow.",
                          who, to, t, n)
        for (who, server), talks in slow.items():
            worst = max(x.slow for x in talks)
            yield Finding("warning", "slow-connect", f"{self._end(server)} took {_span(worst)} to answer {self._name(who)}",
                          "That's only to say hello, before anything is asked. It's far away, busy, or the first packet was lost and sent again.",
                          who, server, talks[0].asked, len(talks))
        if twice:
            yield Finding("note", "twice", f"{copies:,} packets were captured twice",
                          "The capture saw the same traffic at two points, such as a bridge and what's behind it. Sizes and counts are doubled.", count=copies)

    def _lookups(self, end: float) -> Iterable[Finding]:
        lim = self.limits
        waiting = Counter(key[1] for key, t in self._asks.items() if end - t > lim.patience)
        for server, x in self._servers.items():
            lost = x.lost + waiting[server]
            if lost >= 3 and lost >= 0.1 * x.asked:
                yield Finding("warning", "lookups-lost", f"{self._name(server)} didn't answer {lost:,} of {x.asked:,} lookups",
                              "Sites feel slow or don't open while a name can't be looked up. The DNS server is down or out of reach; another may do "
                              "better.", "", server, x.first, lost)
            if x.slow >= 3 and x.slow >= 0.05 * x.asked:
                yield Finding("warning", "lookups-slow", f"{self._name(server)} was slow with {x.slow:,} of {x.asked:,} lookups",
                              f"The slowest took {_span(x.slowest)}. Every new site waits for this first.", "", server, x.first, x.slow)
            if x.failed >= 5 and x.failed >= 0.05 * x.asked:
                yield Finding("warning", "lookups-failed", f"{self._name(server)} couldn't do {x.failed:,} of {x.asked:,} lookups",
                              "It answered, but with an error of its own or a refusal, not that the name doesn't exist.", "", server, x.first, x.failed)
        for who, x in self._missing.items():
            if len(x.seen) >= lim.missing_names:
                yield Finding("warning", "missing-names", f"{self._name(who)} asked for {len(x.seen):,} names that don't exist",
                              f"Such as {', '.join(sorted(x.seen)[:3])}. Unwanted software tries made-up names until one works. A wrong search domain in the "
                              "network settings, or a browser testing the network, does it too.", who, "", x.first, len(x.seen))


def _at(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _host(end: str) -> str:
    return end.rsplit(":", 1)[0].strip("[]")


def _s(n: int) -> str:
    return "" if n == 1 else "s"


def _found(ports: list[int]) -> str:
    if not ports:
        return "None answered."
    return f"Open: {', '.join(map(str, ports[:12]))}" + (f" and {len(ports) - 12} more." if len(ports) > 12 else ".")


def _span(seconds: float) -> str:
    """A length of time, as you'd say it."""
    if seconds < 1:
        return f"{seconds * 1000:.0f} ms"
    if seconds < 120:
        return f"{seconds:.3g} seconds"
    return f"{seconds / 60:.3g} minutes" if seconds < 7200 else f"{seconds / 3600:.3g} hours"
