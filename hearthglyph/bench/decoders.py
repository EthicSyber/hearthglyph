"""What packets say beyond who they're for: which program is talking (TLS, QUIC and SSH handshakes), and
which devices are on the network, by the names they give themselves (DHCP, mDNS and ARP).

::

    cap = read("capture.pcapng")
    for h in cap.handshakes:
        print(h.client, "→", h.server, h.via, h.name, h.version, h.fingerprint)
    for d in cap.devices:
        print(d.mac, d.addresses, d.names, d.kinds)

:class:`Watcher` gathers these as packets go by; :func:`describe` says what one packet is. All of it is
what the devices send in the open, and any of it can be made up by whoever sends it.
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
import struct
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from .quic import VERSIONS as QUIC_VERSIONS, Opening, long_headers
from .sockets import printable
from .tls import cipher_name, client_hello, records, server_hello

if TYPE_CHECKING:
    from .pcap import Decoded, Packet

__all__ = ["Handshake", "Device", "Watcher", "describe", "one_line", "Dhcp", "dhcp", "SshHello", "ssh_hello",
           "mdns_names", "SERVICES", "DHCP_TYPES"]

_MOST = 64 * 1024                                    # the longest handshake it waits for
_WAITING = 1024                                      # conversations it waits on at once
_DEVICES = 4096
#: QUIC packets opened for each second of a capture: each takes a millisecond or two
_OPENED = 200


def _clean(text: str | bytes) -> str:
    return printable(text if isinstance(text, bytes) else text.encode("utf-8", "replace")).replace("\n", " ")


# ------------------------------------------------------------------------ SSH
@dataclass
class SshHello:
    """How one side of an SSH conversation starts: its ``software``, and the ways it offers to talk."""
    software: str
    exchange: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    ciphers: tuple[list[str], list[str]] = ((), ())  # type: ignore[assignment]   # client to server, and back
    macs: tuple[list[str], list[str]] = ((), ())     # type: ignore[assignment]
    compression: tuple[list[str], list[str]] = ((), ())  # type: ignore[assignment]

    def hassh(self, server: bool = False) -> str:
        """The HASSH fingerprint (by Ben Reardon at Salesforce): of the client, or of the ``server``."""
        way = 1 if server else 0
        text = ";".join(",".join(x) for x in (self.exchange, self.ciphers[way], self.macs[way], self.compression[way]))
        return hashlib.md5(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def ssh_hello(data: bytes) -> SshHello | bool:
    """The start of one side of an SSH conversation: False if it isn't one, True if there's more to come."""
    if not data.startswith(b"SSH-"[:len(data)]):
        return False
    line, end, rest = data.partition(b"\n")
    if not end:
        return len(data) < 256
    hello = SshHello(_clean(line.strip()))
    if len(rest) < 6:
        return True
    size, pad, kind = struct.unpack("!IBB", rest[:6])
    if kind != 20 or size > _MOST:
        return False
    if len(rest) < 4 + size:
        return True
    body, at, lists = rest[22:4 + size - pad], 0, []
    for _ in range(10):
        n = int.from_bytes(body[at:at + 4], "big")
        if at + 4 + n > len(body):
            return False
        lists.append([x for x in body[at + 4:at + 4 + n].decode("ascii", "replace").split(",") if x])
        at += 4 + n
    hello.exchange, hello.keys = lists[0], lists[1]
    hello.ciphers, hello.macs, hello.compression = (lists[2], lists[3]), (lists[4], lists[5]), (lists[6], lists[7])
    return hello


# ----------------------------------------------------------------------- DHCP
DHCP_TYPES = {1: "discover", 2: "offer", 3: "request", 4: "decline", 5: "ack", 6: "nak", 7: "release", 8: "inform"}


@dataclass
class Dhcp:
    """A DHCP message: a device asking for an address, or a router giving one."""
    kind: str
    mac: str
    address: str = ""                # the one given (or already used, or asked for)
    name: str = ""                   # what the device calls itself
    vendor: str = ""                 # what its DHCP program calls itself
    server: str = ""
    router: str = ""
    dns: list[str] = field(default_factory=list)
    lease: int = 0
    asks: list[int] = field(default_factory=list)      # the options it wants, in its order


def dhcp(data: bytes) -> Dhcp | None:
    """Read a DHCP (IPv4) message, or None if it isn't one."""
    if len(data) < 241 or data[236:240] != b"\x63\x82\x53\x63" or data[0] not in (1, 2):
        return None
    options: dict[int, bytes] = {}
    at = 240
    while at + 1 < len(data) and data[at] != 255:
        if data[at] == 0:
            at += 1
            continue
        code, size = data[at], data[at + 1]
        options[code] = options.get(code, b"") + data[at + 2:at + 2 + size]
        at += 2 + size

    def address(b: bytes) -> str:
        return str(ipaddress.IPv4Address(b[:4])) if len(b) >= 4 and any(b[:4]) else ""
    if len(options.get(53, b"")) != 1:
        return None
    kind = DHCP_TYPES.get(options[53][0], f"type {options[53][0]}")
    size = min(data[2], 16) if data[1] == 1 else 0
    full = options.get(81, b"")[3:]                                # its full name, perhaps in DNS's own form
    if (options.get(81) or b"\0")[0] & 4:
        full = b".".join(full[i + 1:i + 1 + full[i]] for i in _labels(full))
    servers = options.get(6, b"")
    return Dhcp(kind, data[28:28 + size].hex(":"), address(data[16:20]) or address(data[12:16]) or address(options.get(50, b"")),
                _clean((options.get(12) or full).rstrip(b"\0")), _clean(options.get(60, b"").rstrip(b"\0")),
                address(options.get(54, b"")), address(options.get(3, b"")),
                [address(servers[i:i + 4]) for i in range(0, len(servers) - 3, 4)],
                int.from_bytes(options.get(51, b"")[:4], "big"), list(options.get(55, b"")))


def _labels(data: bytes) -> list[int]:
    out, at = [], 0
    while at < len(data) and data[at]:
        out.append(at)
        at += 1 + data[at]
    return out


# ----------------------------------------------------------------------- mDNS
#: What the services devices announce are, in plain words
SERVICES = {"airplay": "AirPlay", "raop": "AirPlay sound", "googlecast": "Google Cast", "androidtvremote2": "Android TV",
            "ipp": "printer", "ipps": "printer", "printer": "printer", "pdl-datastream": "printer", "scanner": "scanner",
            "uscan": "scanner", "uscans": "scanner", "hap": "HomeKit", "homekit": "HomeKit", "matter": "Matter",
            "matterc": "Matter", "meshcop": "Thread router", "trel": "Thread router", "smb": "shared files",
            "afpovertcp": "shared files", "nfs": "shared files", "adisk": "Time Machine", "ssh": "SSH",
            "sftp-ssh": "SSH", "rfb": "screen sharing", "rdlink": "Apple device", "companion-link": "Apple device",
            "apple-mobdev2": "Apple phone or tablet", "sleep-proxy": "sleep proxy", "http": "web page",
            "https": "web page", "spotify-connect": "Spotify", "sonos": "Sonos", "hue": "Hue lights",
            "workstation": "computer", "device-info": "", "daap": "music", "dacp": "music", "mqtt": "MQTT"}
_SERVICE = re.compile(r"^(?:(.*?)\.)?_([^.]+)\._(?:tcp|udp)\.local\.?$", re.I | re.S)


def _spoken(name: str) -> str:
    """A name from the DNS reader, with its accents and emoji put back."""
    raw = re.sub(rb"\\x([0-9a-f]{2})", lambda m: bytes([int(m.group(1), 16)]), name.encode("ascii", "replace"))
    return _clean(raw)


def mdns_names(message: Any) -> tuple[set[str], set[str], set[str]]:
    """What a device says about itself in an mDNS answer (a :class:`~hearthglyph.bench.dns.Message`): its
    names, its services in plain words, and its addresses."""
    names: set[str] = set()
    kinds: set[str] = set()
    addresses: set[str] = set()
    if not message.qr:                               # a question can list what others have said
        return names, kinds, addresses
    for r in message.answers + message.additional:
        said = [r.name]
        if r.type in ("A", "AAAA"):
            if r.name.lower().rstrip(".").endswith(".local"):
                names.add(_spoken(r.name.rstrip(".")[:-6]))
            addresses.add(str(r.data))
            continue
        if r.type == "PTR":
            said = [str(r.data)]
        elif r.type == "SRV" and isinstance(r.data, dict) and str(r.data.get("target", "")).lower().endswith(".local."):
            names.add(_spoken(r.data["target"][:-7]))
        elif r.type not in ("SRV", "TXT"):
            continue
        for text in said:
            m = _SERVICE.match(text)
            if m is None:
                continue
            service = m.group(2).lower()
            kinds.add(SERVICES.get(service, _clean(service)))
            # most call an instance by the device's name; these put a number or a code there
            if m.group(1) and service in ("airplay", "ipp", "ipps", "printer", "smb", "rfb", "ssh", "device-info", "companion-link"):
                names.add(_spoken(m.group(1)))
    return {n for n in names if n}, {k for k in kinds if k}, addresses


# ------------------------------------------------------------------ what's kept
@dataclass
class Handshake:
    """How an encrypted conversation started, from what's said in the open. ``via`` is ``tls``, ``quic`` or
    ``ssh``; ``fingerprint`` is the client's (JA4, or HASSH for SSH) and ``answer`` the server's (JA3S, or
    HASSH). ``version`` and ``cipher`` are what the server chose, once its answer is seen; until then
    ``version`` is the newest offered."""
    t: float
    client: str
    server: str
    via: str
    name: str = ""                   # the site asked for
    version: str = ""
    alpn: str = ""                   # the protocols offered inside, like "h2, http/1.1"
    fingerprint: str = ""
    ja3: str = ""
    cipher: str = ""
    answer: str = ""
    client_software: str = ""        # SSH's say what they are
    server_software: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {k: round(v, 6) if k == "t" else v for k, v in vars(self).items()}


@dataclass
class Device:
    """Something on the network, by what it says of itself."""
    mac: str = ""
    addresses: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)
    vendor: str = ""                 # what its DHCP program calls itself
    seen: set[str] = field(default_factory=set)        # arp, dhcp, mdns

    @property
    def made_up(self) -> bool:
        """Whether the hardware address was made up by the device, as phones do to stay private."""
        return bool(self.mac) and bool(int(self.mac[:2], 16) & 2)

    def to_dict(self) -> dict[str, Any]:
        return {"mac": self.mac, "private_mac": self.made_up, "addresses": sorted(self.addresses, key=_by_address),
                "names": sorted(self.names), "kinds": sorted(self.kinds), "vendor": self.vendor, "seen": sorted(self.seen)}


def _by_address(text: str) -> tuple[int, int]:
    a = ipaddress.ip_address(text)
    return a.version, int(a)


class _Wait:
    """One side's first bytes, put in order until there's enough of them to read."""

    def __init__(self, seq: int, read: Callable[[bytes], Any]):
        self.seq, self.read = seq, read
        self.parts: dict[int, bytes] = {}

    def add(self, seq: int, data: bytes) -> bytes:
        at = seq - self.seq & 0xFFFFFFFF
        if at < _MOST and len(data) > len(self.parts.get(at, b"")):
            self.parts[at] = data
        out = bytearray()
        for at in sorted(self.parts):
            if at > len(out):
                break
            out += self.parts[at][len(out) - at:]
        return bytes(out)


class Watcher:
    """Gathers :class:`Handshake` and :class:`Device` records from packets, one at a time."""

    def __init__(self) -> None:
        self.handshakes: list[Handshake] = []
        self._devices: dict[str, Device] = {}
        self._waits: dict[tuple[str, str], _Wait] = {}
        self._open: dict[tuple[str, str], Handshake] = {}          # by client and server, for the answer
        self._quic: dict[tuple[str, str], Opening | None] = {}     # None once it's read, or given up on
        self._second, self._opened = 0, 0

    @property
    def devices(self) -> list[Device]:
        """The devices, by address."""
        return sorted(self._devices.values(), key=lambda d: (min(map(_by_address, d.addresses), default=(9, 0)), d.mac))

    def add(self, p: "Packet", d: "Decoded", src: str, dst: str) -> str:
        """Look at a packet, already decoded (whole, if it was split), between two ends written
        ``address:port``. Gives back what the conversation is, when this packet shows it: ``tls``, ``quic``..."""
        if d.proto == "tcp" and d.payload:
            return self._tcp(p.t, d, src, dst)
        if d.proto == "udp" and d.payload:
            if d.sport in (67, 68) and d.dport in (67, 68):
                self._dhcp(d)
            elif d.payload[0] & 0xC0 == 0xC0 and d.sport not in (53, 5353):
                return self._udp(p.t, d, src, dst)
        elif d.proto == "arp":
            mac = _mac_of(p, arp=True)
            if mac and d.src != "0.0.0.0":
                self._device(mac, d.src, "arp")
        return ""

    # ----------------------------------------------------------- conversations
    def _tcp(self, t: float, d: "Decoded", src: str, dst: str) -> str:
        key = (src, dst)
        wait = self._waits.get(key)
        if wait is None:
            pl = d.payload
            if pl[:2] == b"\x16\x03" and pl[5:6] in (b"", b"\x01", b"\x02"):
                read: Callable[[bytes], Any] = records
            elif pl[:4] == b"SSH-":
                read = ssh_hello
            else:
                return ""
            if len(self._waits) >= _WAITING:
                self._waits.pop(next(iter(self._waits)))
            wait = self._waits[key] = _Wait(d.seq, read)
        data = wait.add(d.seq, d.payload)
        got = wait.read(data)
        if got is None or got is True:               # more to come
            return ""
        del self._waits[key]
        if not got:
            return ""
        if isinstance(got, SshHello):
            self._ssh(t, d, got, src, dst)
            return "ssh"
        if got[0] == 1:
            hello = client_hello(got)
            if hello is None:
                return ""
            if key not in self._open:                # a second one means the first was turned down
                self._start(Handshake(t, src, dst, "tls", _clean(hello.server_name), hello.version,
                                      _clean(", ".join(hello.alpn)), hello.ja4(), hello.ja3()))
            return "tls"
        answer = server_hello(got)
        if answer is None:
            return ""
        h = self._open.get((dst, src))
        if answer.retry:
            return "tls"
        if h is None:                                # the hello itself wasn't captured
            h = Handshake(t, dst, src, "tls")
            self.handshakes.append(h)
        elif h.answer:
            return "tls"
        h.version, h.cipher, h.answer = answer.version, cipher_name(answer.cipher), answer.ja3s()
        self._open.pop((dst, src), None)             # the same ports can be used again
        return "tls"

    def _start(self, h: Handshake) -> None:
        self.handshakes.append(h)
        while len(self._open) >= _WAITING:
            self._open.pop(next(iter(self._open)))
        self._open[h.client, h.server] = h

    def _ssh(self, t: float, d: "Decoded", hello: SshHello, src: str, dst: str) -> None:
        h = self._open.get((src, dst)) or self._open.get((dst, src))
        if h is None or h.via != "ssh":
            server = d.sport == 22 or d.dport != 22 and d.sport < d.dport       # either side can speak first
            h = Handshake(t, *((dst, src) if server else (src, dst)), "ssh")
            self._start(h)
        if h.server == src:
            h.server_software, h.answer = hello.software, hello.hassh(server=True)
        else:
            h.client_software, h.fingerprint = hello.software, hello.hassh()
        h.version = hello.software.split("-")[1] if hello.software.count("-") > 1 else ""
        h.name = h.server_software
        if h.fingerprint and h.answer:
            self._open.pop((h.client, h.server), None)

    def _udp(self, t: float, d: "Decoded", src: str, dst: str) -> str:
        key = (src, dst)
        if (dst, src) in self._quic:
            return ""                                # the server's side
        if key in self._quic and self._quic[key] is None:
            return ""
        headers = long_headers(d.payload)
        if not any(h.kind == "initial" for h in headers):
            return ""
        if int(t) != self._second:
            self._second, self._opened = int(t), 0
        if self._opened >= _OPENED:
            return "quic"
        opening = self._quic.get(key)
        if opening is None:
            while len(self._quic) >= _WAITING:
                self._quic.pop(next(iter(self._quic)))
            opening = self._quic[key] = Opening()
        before = opening.tried
        done = opening.add(d.payload)
        self._opened += opening.tried - before
        if not done:
            if opening.tried >= 12:
                self._quic[key] = None
            return "quic" if opening.version else ""
        self._quic[key] = None
        hello = client_hello(opening.message)
        if hello is not None:
            self.handshakes.append(Handshake(t, src, dst, "quic", _clean(hello.server_name), hello.version,
                                             _clean(", ".join(hello.alpn)), hello.ja4(quic=True), hello.ja3()))
        return "quic"

    # ----------------------------------------------------------------- devices
    def _device(self, mac: str, address: str, seen: str) -> Device | None:
        key = mac or address
        if not key:
            return None
        found = self._devices.get(key)
        if found is None:
            if len(self._devices) >= _DEVICES:
                return None
            found = self._devices[key] = Device(mac)
        if address and address != "0.0.0.0":
            found.addresses.add(address)
        found.seen.add(seen)
        return found

    def _dhcp(self, d: "Decoded") -> None:
        m = dhcp(d.payload)
        if m is None or not m.mac:
            return
        found = self._device(m.mac, m.address if m.kind in ("ack", "inform") else "", "dhcp")
        if found is not None and d.sport == 68:      # what the device says itself
            if m.name:
                found.names.add(m.name)
            found.vendor = m.vendor or found.vendor

    def mdns(self, p: "Packet", d: "Decoded", message: Any) -> None:
        """Look at an mDNS message that's been read."""
        names, kinds, addresses = mdns_names(message)
        if not (names or kinds or addresses):
            return
        found = self._device(_mac_of(p), d.src, "mdns")
        if found is not None and len(found.names) < 32:
            found.names |= names
            found.kinds |= kinds


def _mac_of(p: "Packet", arp: bool = False) -> str:
    """The hardware address a packet came from (or, for ARP, the one it's about)."""
    if p.linktype != 1 or len(p.data) < 14:
        return ""
    if arp:
        at = 14
        while p.data[at - 2:at] in (b"\x81\x00", b"\x88\xa8"):
            at += 4
        mac = p.data[at + 8:at + 14]
    else:
        mac = p.data[6:12]
    return "" if len(mac) < 6 or not any(mac) or mac[0] & 1 else mac.hex(":")


# ------------------------------------------------------------------ one packet
_TLS_KINDS = {20: "cipher change", 21: "alert", 22: "handshake", 23: "data"}
_HANDSHAKES = {1: "hello", 2: "server hello", 4: "ticket", 11: "certificate", 14: "server done", 16: "key exchange"}


def one_line(d: "Decoded") -> str:
    """What a packet carries, in a few words, or ``""``; quick enough for every packet in a list."""
    pl = d.payload
    if not pl:
        return ""
    if d.proto == "tcp":
        if len(pl) > 5 and pl[0] in _TLS_KINDS and pl[1] == 3 and pl[2] < 5:
            if pl[0] != 22:
                return "TLS " + _TLS_KINDS[pl[0]]
            if pl[5] == 1:
                from .pcap import tls_server_name
                return _clean(f"TLS hello {tls_server_name(pl)}".rstrip())
            return "TLS " + _HANDSHAKES.get(pl[5], "handshake")
        if pl[:4] == b"SSH-":
            return _clean(pl.split(b"\n")[0].strip()[:60])
        if pl[:14] == b"PRI * HTTP/2.0":
            return "HTTP/2"
        first = pl[:100].split(b"\r\n")[0]
        if first[:7] == b"HTTP/1." or re.match(rb"[A-Z]{3,8} \S+( HTTP/1\.\d)?$", first) and b"/" in first:
            return _clean(first[:60])
        return ""
    if d.proto != "udp":
        return ""
    if d.sport in (67, 68) or d.dport in (67, 68):
        m = dhcp(pl)
        return f"DHCP {m.kind}" + (f" {m.name or m.address}" if m.name or m.address else "") if m else ""
    if {53, 5353} & {d.sport, d.dport}:
        from .dns import DnsError, parse_message
        try:
            q = parse_message(pl)
        except (DnsError, struct.error, IndexError):
            return ""
        what = "mDNS" if 5353 in (d.sport, d.dport) else "DNS"
        name, kind = q.questions[0] if q.questions else (q.answers[0].name, q.answers[0].type) if q.answers else ("", "")
        return _clean(f"{what} {'answer' if q.qr else 'question'} {name.rstrip('.')} {kind}").rstrip()
    if pl[0] & 0x80:
        found = long_headers(pl)
        if found:
            return f"QUIC {QUIC_VERSIONS.get(found[0].version, '')} ".replace("  ", " ") + ", ".join(dict.fromkeys(h.kind for h in found))
    return ""


def describe(d: "Decoded") -> list[str]:
    """What a packet carries, in as many lines as it takes: a handshake's versions and fingerprints, DHCP's
    details, the answers to a lookup. Empty if there's nothing it knows."""
    pl = d.payload
    out: list[str] = []
    if d.proto == "tcp" and pl[:2] == b"\x16\x03":
        message = records(pl)
        if message is None:
            return [one_line(d), "(it goes on in the next packet)"]
        hello = client_hello(message)
        answer = server_hello(message)
        if hello:
            out += _hello_lines("TLS", hello, False)
        elif answer:
            out += [f"TLS {'asking for another hello' if answer.retry else 'server hello'}: {answer.version}, "
                    f"{cipher_name(answer.cipher)}", f"JA3S {answer.ja3s()}"]
    elif d.proto == "tcp" and pl[:4] == b"SSH-":
        out.append(one_line(d))
        ssh = ssh_hello(pl)
        if isinstance(ssh, SshHello):
            out += ["key exchange: " + _clean(", ".join(ssh.exchange)), "ciphers: " + _clean(", ".join(ssh.ciphers[0]))]
    elif d.proto == "udp" and pl:
        m = dhcp(pl) if {67, 68} & {d.sport, d.dport} else None
        if m:
            out += [f"DHCP {m.kind} for {m.mac}"] + [f"{k}: {v}" for k, v in (
                ("address", m.address), ("name", m.name), ("program", m.vendor), ("server", m.server), ("router", m.router),
                ("DNS servers", ", ".join(m.dns)), ("lease", f"{m.lease:,} seconds" if m.lease else ""),
                ("asks for options", ", ".join(map(str, m.asks)))) if v]
        elif {53, 5353} & {d.sport, d.dport}:
            from .dns import DnsError, parse_message
            try:
                q = parse_message(pl)
            except (DnsError, struct.error, IndexError):
                return []
            out.append(one_line(d))
            out += [_clean(f"  {r.name} {r.type} {r.text}") for r in (q.answers + q.authority + q.additional)[:40]]
        elif pl[0] & 0x80:
            for h in long_headers(pl):
                out.append(f"QUIC {h.kind} {QUIC_VERSIONS.get(h.version, '')}".rstrip()
                           + f", to {h.dcid.hex() or '(none)'}, from {h.scid.hex() or '(none)'}")
            opening = Opening()
            if out and opening.add(pl):
                found = client_hello(opening.message)
                out += _hello_lines("QUIC", found, True) if found else []
            elif opening.version:
                out.append("(its hello goes on in another packet)")
    return out


def _hello_lines(what: str, h: Any, quic: bool) -> list[str]:
    return [f"{what} hello for {_clean(h.server_name) or '(no name)'}", f"offers TLS {h.version}, {len(h.ciphers)} ciphers"
            + (f", and inside it {_clean(', '.join(h.alpn))}" if h.alpn else ""), f"JA4 {h.ja4(quic)}", f"JA3 {h.ja3()}"]
