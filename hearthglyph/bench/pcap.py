"""Packet captures read in pure Python: ``.pcap`` and ``.pcapng`` files (from tcpdump, Wireshark,
dumpcap...) opened, their packets decoded, and summed up into what people look for: who talked
to whom (flows), which protocols, what was looked up (DNS), which sites were visited (HTTP hosts,
TLS server names), and the top talkers.

::

    cap = read("capture.pcapng")
    cap.summary()                      # packets, bytes, time span, protocols
    for f in cap.flows[:10]:           # biggest first
        print(f.proto, f.a, f.b, f.packets, f.bytes, f.app)
    cap.dns                            # [(time, client, name, type, answers)]
    cap.names                          # [(time, client, server, "tls"/"http", name)]

Link types read: Ethernet (with VLAN tags), raw IP, Linux cooked captures (SLL and SLL2), and
BSD loopback. :func:`write_pcap` and :func:`build` make captures (the tests use them).
"""
from __future__ import annotations

import ipaddress
import re
import struct
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO, Callable, Iterable, Iterator

from ..errors import CorruptSaveError, HearthValueError, StorageError

if TYPE_CHECKING:
    from .decoders import Device, Handshake
    from .dissect import Message, Protocol
    from .expert import Expert, Finding
    from .filters import Filter

__all__ = ["PcapError", "Packet", "Decoded", "Flow", "Capture", "read", "read_bytes", "packets", "decode",
           "tls_server_name", "http_request", "Piece", "Reassembler", "write_pcap", "build", "MAX_PACKETS", "LINKTYPES", "Summarizer",
           "summarize", "PcapWriter", "PcapngWriter", "RotatingWriter", "Heard", "MAX_MESSAGES", "parse_rotate", "ICMP_TYPES", "ICMP6_TYPES"]

#: Packets kept for the packet list (flows and counts cover every packet however many there are).
MAX_PACKETS = 200_000
LINKTYPES = {0: "loopback", 1: "ethernet", 101: "raw ip", 108: "loopback", 113: "linux cooked",
             228: "raw ipv4", 229: "raw ipv6", 276: "linux cooked v2"}
APPS = {53: "dns", 80: "http", 443: "https", 22: "ssh", 25: "smtp", 587: "smtp", 465: "smtps", 993: "imaps",
        143: "imap", 110: "pop3", 995: "pop3s", 123: "ntp", 67: "dhcp", 68: "dhcp", 5353: "mdns", 1900: "ssdp",
        3389: "rdp", 445: "smb", 139: "netbios", 137: "netbios", 21: "ftp", 23: "telnet", 3306: "mysql",
        5432: "postgres", 6379: "redis", 8080: "http", 8443: "https", 853: "dns-over-tls", 5060: "sip",
        51820: "wireguard", 1194: "openvpn", 389: "ldap", 636: "ldaps", 161: "snmp", 514: "syslog"}


class PcapError(CorruptSaveError):
    """A file that isn't a packet capture, or is damaged."""


# ---------------------------------------------------------------- reading
@dataclass
class Packet:
    """One captured packet: when (seconds since 1970), its bytes as captured, and how long it
    really was (``length``; longer than ``data`` when the capture cut it short)."""
    t: float
    data: bytes
    linktype: int
    length: int
    interface: int = 0


def _classic(f: BinaryIO, head: bytes) -> Iterator[Packet]:
    magic = head[:4]
    order = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">", b"\x4d\x3c\xb2\xa1": "<",
             b"\xa1\xb2\x3c\x4d": ">"}[magic]
    nano = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    rest = f.read(20)
    if len(rest) < 20:
        raise PcapError("the capture's header is cut short")
    linktype = struct.unpack(order + "I", rest[16:20])[0] & 0x0FFFFFFF
    div = 1e9 if nano else 1e6
    while True:
        h = f.read(16)
        if not h:
            return
        if len(h) < 16:
            return                                   # a capture cut off mid-packet: keep what came before
        sec, frac, incl, orig = struct.unpack(order + "IIII", h)
        if incl > 256 * 1024 * 1024:
            raise PcapError("a packet says it's bigger than 256 MB: the file is damaged")
        data = f.read(incl)
        if len(data) < incl:
            return
        yield Packet(sec + frac / div, data, linktype, orig)


def _ng(f: BinaryIO, head: bytes, names: list[str]) -> Iterator[Packet]:
    order = "<"
    ifaces: list[tuple[int, float]] = []            # (linktype, seconds per tick)
    before = 0
    first = True
    buf = head
    while True:
        h = buf + f.read(8 - len(buf)) if len(buf) < 8 else buf[:8]
        buf = b""
        if len(h) < 8:
            return
        btype = struct.unpack(order + "I", h[:4])[0]
        if first or btype == 0x0A0D0D0A:
            bom = f.read(4)
            if len(bom) < 4:
                return
            order = "<" if bom == b"\x4d\x3c\x2b\x1a" else ">" if bom == b"\x1a\x2b\x3c\x4d" else ""
            if not order:
                raise PcapError("the pcapng section header is damaged")
            blen = struct.unpack(order + "I", h[4:8])[0]
            body = bom + f.read(blen - 12)
            ifaces, before = [], len(names)          # each section numbers its own from 0
            first = False
            continue
        blen = struct.unpack(order + "I", h[4:8])[0]
        if blen < 12 or blen > 256 * 1024 * 1024:
            raise PcapError("a pcapng block has an impossible length: the file is damaged")
        body = f.read(blen - 8)
        if len(body) < blen - 8:
            return
        body = body[:-4]                             # the length again, at the end
        if btype == 1:                               # interface description
            linktype = struct.unpack(order + "H", body[:2])[0]
            tick, name = 1e-6, ""
            opts = body[8:]
            i = 0
            while i + 4 <= len(opts):
                code, olen = struct.unpack(order + "HH", opts[i:i + 4])
                if code == 0:
                    break
                if code == 9 and olen >= 1:          # if_tsresol
                    v = opts[i + 4]
                    tick = 2.0 ** -(v & 0x7F) if v & 0x80 else 10.0 ** -v
                elif code == 2:                      # if_name
                    name = _line(opts[i + 4:i + 4 + olen].decode("utf-8", "replace"))
                i += 4 + olen + (-olen % 4)
            ifaces.append((linktype, tick))
            names.append(name or f"interface {len(names)}")
        elif btype == 6:                             # enhanced packet
            iface, hi, lo, incl, orig = struct.unpack(order + "IIIII", body[:20])
            lt, tick = ifaces[iface] if iface < len(ifaces) else (1, 1e-6)
            yield Packet(((hi << 32) | lo) * tick, body[20:20 + incl], lt, orig, before + iface)
        elif btype == 3:                             # simple packet
            orig = struct.unpack(order + "I", body[:4])[0]
            lt = ifaces[0][0] if ifaces else 1
            yield Packet(0.0, body[4:4 + orig], lt, orig, before)
        elif btype == 2:                             # the old packet block
            iface, _drops, hi, lo, incl, orig = struct.unpack(order + "HHIIII", body[:20])
            lt, tick = ifaces[iface] if iface < len(ifaces) else (1, 1e-6)
            yield Packet(((hi << 32) | lo) * tick, body[20:20 + incl], lt, orig, before + iface)


def packets(f: BinaryIO, interfaces: list[str] | None = None) -> Iterator[Packet]:
    """The packets in an open capture file (pcap or pcapng), one at a time. The names of the interfaces they
    came from are added to ``interfaces`` as they're met, in the order ``Packet.interface`` numbers them.

    :raises PcapError: it isn't a capture
    """
    head = f.read(4)
    if head in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        return _classic(f, head)
    if head == b"\x0a\x0d\x0d\x0a":
        return _ng(f, head + f.read(4), [] if interfaces is None else interfaces)
    raise PcapError("that isn't a packet capture (.pcap or .pcapng)",
                    hint="save captures from Wireshark or tcpdump -w, as pcap or pcapng")


# --------------------------------------------------------------- decoding
@dataclass
class Piece:
    """One piece of an IP packet that was split on the way: which packet (``id``), where it goes
    (``offset``), whether ``more`` come after it, and its bytes (``size`` of them on the wire)."""
    id: int
    offset: int
    more: bool
    number: int                      # the IP protocol
    data: bytes
    size: int


@dataclass
class Decoded:
    """What a packet is: addresses, ports, protocol, and what it carries."""
    proto: str = ""                  # tcp, udp, icmp, icmpv6, arp, or the IP protocol number
    src: str = ""
    dst: str = ""
    sport: int = 0
    dport: int = 0
    flags: str = ""                  # TCP flags: S, A, F, R, P, U
    payload: bytes = b""
    ip: int = 0                      # 4 or 6
    info: str = ""
    length: int = 0                  # the whole packet's bytes on the wire
    size: int = 0                    # the payload's bytes on the wire (more than ``payload`` if it was cut short)
    seq: int = 0                     # TCP: where its payload goes in the conversation
    ack: int = 0                     # TCP: how far the other side's was received
    window: int = 0                  # TCP: how much more it has room for, before any scaling
    messages: "list[Message]" = field(default_factory=list)        # of described protocols, that end in it
    piece: Piece | None = None       # set if it's one piece of a packet split on the way


_IP_PROTOS = {1: "icmp", 2: "igmp", 6: "tcp", 17: "udp", 47: "gre", 50: "esp", 58: "icmpv6", 89: "ospf", 132: "sctp"}
_TCP_FLAGS = ((0x02, "S"), (0x10, "A"), (0x01, "F"), (0x04, "R"), (0x08, "P"), (0x20, "U"))

#: ICMP message types by number (RFC 792 and later)
ICMP_TYPES = {0: "echo reply", 3: "unreachable", 4: "source quench", 5: "redirect", 8: "echo request",
              9: "router advertisement", 10: "router solicitation", 11: "time exceeded",
              12: "parameter problem", 13: "timestamp request", 14: "timestamp reply"}
#: ICMPv6 message types by number (RFC 4443, 4861, 2710, 3810 and others)
ICMP6_TYPES = {1: "unreachable", 2: "packet too big", 3: "time exceeded", 4: "parameter problem",
               128: "echo request", 129: "echo reply", 130: "multicast listener query",
               131: "multicast listener report", 132: "multicast listener done", 133: "router solicitation",
               134: "router advertisement", 135: "neighbour solicitation", 136: "neighbour advertisement",
               137: "redirect", 141: "inverse neighbour solicitation", 142: "inverse neighbour advertisement",
               143: "multicast listener report v2", 151: "multicast router advertisement",
               152: "multicast router solicitation", 153: "multicast router termination"}


def _ip(data: bytes, d: Decoded) -> None:
    if not data:
        return
    v = data[0] >> 4
    if v == 4 and len(data) >= 20:
        ihl = (data[0] & 0x0F) * 4
        total = struct.unpack("!H", data[2:4])[0] or len(data)
        proto = data[9]
        split = struct.unpack("!H", data[6:8])[0]
        d.ip, d.src, d.dst = 4, str(ipaddress.IPv4Address(data[12:16])), str(ipaddress.IPv4Address(data[16:20]))
        body, room = data[ihl:total], total - ihl
        if split & 0x3FFF:                           # more to come, or not the first
            d.piece = Piece(struct.unpack("!H", data[4:6])[0], (split & 0x1FFF) * 8, bool(split & 0x2000), proto,
                            body, room)
        if split & 0x1FFF:                                    # a later fragment: no ports in it
            d.proto, d.info = _IP_PROTOS.get(proto, str(proto)), "fragment"
            return
    elif v == 6 and len(data) >= 40:
        proto = data[6]
        d.ip, d.src, d.dst = 6, str(ipaddress.IPv6Address(data[8:24])), str(ipaddress.IPv6Address(data[24:40]))
        room = struct.unpack("!H", data[4:6])[0]
        body = data[40:40 + room]
        hops = 0
        while proto in (0, 43, 60, 51) and len(body) >= 8 and hops < 8:      # extension headers
            proto, ext = body[0], (body[1] + 1) * 8 if proto != 51 else (body[1] + 2) * 4
            body, room = body[ext:], room - ext
            hops += 1
        if proto == 44 and len(body) >= 8:            # fragment header
            split, ident = struct.unpack("!HI", body[2:8])
            proto, body, room = body[0], body[8:], room - 8
            if split & 0xFFF9:
                d.piece = Piece(ident, split & 0xFFF8, bool(split & 1), proto, body, room)
            if split >> 3:                           # a later fragment: no ports in it
                d.proto, d.info = _IP_PROTOS.get(proto, str(proto)), "fragment"
                return
    else:
        return
    if proto == 6 and len(body) >= 20:
        d.proto = "tcp"
        d.sport, d.dport = struct.unpack("!HH", body[:4])
        d.seq, d.ack = struct.unpack("!II", body[4:12])
        d.window = struct.unpack("!H", body[14:16])[0]
        off = (body[12] >> 4) * 4
        fl = body[13]
        d.flags = "".join(c for bit, c in _TCP_FLAGS if fl & bit)
        d.payload, d.size = body[off:], max(0, room - off)
    elif proto == 17 and len(body) >= 8:
        d.proto = "udp"
        d.sport, d.dport = struct.unpack("!HH", body[:4])
        d.payload, d.size = body[8:], max(0, room - 8)
    elif proto == 1:
        d.proto = "icmp"
        if body:
            d.info = ICMP_TYPES.get(body[0], f"type {body[0]}")
    elif proto == 58:
        d.proto = "icmpv6"
        if body:
            d.info = ICMP6_TYPES.get(body[0], f"type {body[0]}")
    else:
        d.proto = str(proto) if proto in (6, 17) else _IP_PROTOS.get(proto, str(proto))      # a header cut short


def decode(p: Packet) -> Decoded:
    """Take a packet apart as far as its link type allows."""
    d = Decoded(length=p.length)
    data, lt = p.data, p.linktype
    try:
        if lt == 1:
            if len(data) < 14:
                return d
            etype = struct.unpack("!H", data[12:14])[0]
            off = 14
            while etype in (0x8100, 0x88A8) and len(data) >= off + 4:       # VLAN tags
                etype = struct.unpack("!H", data[off + 2:off + 4])[0]
                off += 4
            if etype == 0x0806 and len(data) >= off + 28:
                a = data[off:]
                op = struct.unpack("!H", a[6:8])[0]
                d.proto, d.src, d.dst = "arp", str(ipaddress.IPv4Address(a[14:18])), str(ipaddress.IPv4Address(a[24:28]))
                d.info = "who has " + d.dst if op == 1 else f"{d.src} is at {a[8:14].hex(':')}" if op == 2 else ""
                return d
            if etype in (0x0800, 0x86DD):
                _ip(data[off:], d)
            return d
        if lt in (101, 228, 229):
            _ip(data, d)
        elif lt == 113 and len(data) >= 16:
            if struct.unpack("!H", data[14:16])[0] in (0x0800, 0x86DD):
                _ip(data[16:], d)
        elif lt == 276 and len(data) >= 20:
            if struct.unpack("!H", data[0:2])[0] in (0x0800, 0x86DD):
                _ip(data[20:], d)
        elif lt in (0, 108) and len(data) >= 4:
            _ip(data[4:], d)
    except (struct.error, ValueError, IndexError):
        pass
    return d


# ------------------------------------------------------------ what it carries
def tls_server_name(payload: bytes) -> str:
    """The site a TLS ClientHello asks for (its SNI), or ``""``."""
    try:
        if len(payload) < 43 or payload[0] != 0x16 or payload[5] != 0x01:
            return ""
        p = 9 + 2 + 32                                # record and handshake headers, version, random
        p += 1 + payload[p]                           # session id
        p += 2 + struct.unpack("!H", payload[p:p + 2])[0]     # cipher suites
        p += 1 + payload[p]                           # compression
        end = p + 2 + struct.unpack("!H", payload[p:p + 2])[0]
        p += 2
        while p + 4 <= min(end, len(payload)):
            etype, elen = struct.unpack("!HH", payload[p:p + 4])
            if etype == 0:
                q = p + 4 + 2
                if payload[q] == 0:
                    n = struct.unpack("!H", payload[q + 1:q + 3])[0]
                    return payload[q + 3:q + 3 + n].decode("ascii", "replace")
            p += 4 + elen
    except (IndexError, struct.error):
        pass
    return ""


def http_request(payload: bytes) -> tuple[str, str, str] | None:
    """``(method, path, host)`` if the payload starts an HTTP/1 request, else None."""
    if not payload[:8].split(b" ")[0] in (b"GET", b"POST", b"PUT", b"HEAD", b"DELETE", b"PATCH", b"OPTIONS",
                                           b"CONNECT"):
        return None
    head = payload.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace").split("\r\n")
    parts = head[0].split(" ")
    if len(parts) < 3 or not parts[2].startswith("HTTP/"):
        return None
    host = next((ln.split(":", 1)[1].strip() for ln in head[1:] if ln.lower().startswith("host:")), "")
    return parts[0], parts[1], host


# ------------------------------------------------------------- the summary
@dataclass
class Flow:
    """A conversation between two endpoints (both directions together): ``a`` started it when
    that's known (it sent the first packet)."""
    proto: str
    a: str
    b: str
    packets: int = 0
    bytes: int = 0
    first: float = 0.0
    last: float = 0.0
    a_bytes: int = 0
    b_bytes: int = 0
    flags: set = field(default_factory=set)
    names: set = field(default_factory=set)
    kit: str = ""                    # the described protocol found in it
    seen: str = ""                   # what it turned out to be: tls, quic, ssh, http or http2

    @property
    def app(self) -> str:
        """What it probably was, from its ports (and what was seen in it)."""
        if self.kit:
            return self.kit
        if self.seen in ("quic", "ssh", "http2"):
            return self.seen
        for end in (self.b, self.a):
            port = end.rsplit(":", 1)[-1]
            if port.isdigit() and int(port) in APPS:
                return APPS[int(port)]
        return self.seen

    @property
    def duration(self) -> float:
        return self.last - self.first

    def to_dict(self) -> dict[str, Any]:
        return {"proto": self.proto, "a": self.a, "b": self.b, "app": self.app, "packets": self.packets,
                "bytes": self.bytes, "a_bytes": self.a_bytes, "b_bytes": self.b_bytes,
                "first": round(self.first, 6), "duration": round(self.duration, 6),
                "flags": "".join(sorted(self.flags)), "names": sorted(self.names)}


def _end(addr: str, port: int, proto: str) -> str:
    if proto not in ("tcp", "udp"):
        return addr
    return f"[{addr}]:{port}" if ":" in addr else f"{addr}:{port}"


@dataclass
class Heard:
    """A message of a described protocol: when, between which ends, and the number of the packet it ends in (from 1)."""
    t: float
    src: str
    dst: str
    packet: int
    message: "Message"

    def to_dict(self) -> dict[str, Any]:
        return {"t": round(self.t, 6), "src": self.src, "dst": self.dst, "packet": self.packet, **self.message.to_dict()}


#: Messages kept (every one is counted)
MAX_MESSAGES = 50_000


@dataclass
class Capture:
    """A whole capture, summed up: :attr:`flows` (biggest first), :attr:`protocols`,
    :attr:`talkers`, :attr:`dns`, :attr:`names` and the first :data:`MAX_PACKETS` :attr:`packets`."""
    path: str = ""
    count: int = 0
    bytes: int = 0
    first: float | None = None
    last: float | None = None
    linktypes: Counter = field(default_factory=Counter)
    protocols: Counter = field(default_factory=Counter)
    talkers: Counter = field(default_factory=Counter)
    flows: list[Flow] = field(default_factory=list)
    dns: list[tuple[float, str, str, str, list[str]]] = field(default_factory=list)
    names: list[tuple[float, str, str, str, str]] = field(default_factory=list)
    handshakes: list[Handshake] = field(default_factory=list)      # how encrypted conversations started
    devices: list[Device] = field(default_factory=list)            # what's on the network, by its own account
    packets: list[tuple[Packet, Decoded]] = field(default_factory=list)
    truncated: int = 0
    undecoded: int = 0
    filter: str = ""                 # the filter it was read with, and how many packets that left out
    left_out: int = 0
    dropped: int = 0                 # packets a live capture missed, when they came too fast
    messages: list[Heard] = field(default_factory=list)            # of described protocols: the first MAX_MESSAGES
    message_counts: Counter = field(default_factory=Counter)       # all of them, by protocol
    interfaces: list[str] = field(default_factory=list)            # by name, as Packet.interface numbers them
    per_interface: Counter = field(default_factory=Counter)        # packets from each, by that number
    _expert: Expert | None = field(default=None, repr=False)
    _found: tuple[Any, list[Finding]] = field(default=(None, []), repr=False)

    @property
    def findings(self) -> list[Finding]:
        """What's worth a look, the most serious first (see :mod:`hearthglyph.bench.expert`)."""
        if self._expert is None:
            return []
        if self._found[0] != (self.count, self.dropped):
            self._found = ((self.count, self.dropped),
                           self._expert.findings(self.last or 0.0, self.handshakes, self.devices, self.dropped))
        return self._found[1]

    @property
    def duration(self) -> float:
        return (self.last - self.first) if self.first is not None and self.last is not None else 0.0

    def interface(self, number: int) -> str:
        """An interface's name, from a packet's number for it."""
        return self.interfaces[number] if number < len(self.interfaces) else f"interface {number}"

    def summary(self) -> dict[str, Any]:
        def when(t: float | None) -> str | None:
            return None if t is None else time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + "Z"
        kept: dict[str, Any] = {"filter": self.filter, "left_out": self.left_out} if self.filter else {}
        if len(self.per_interface) > 1:
            kept["interfaces"] = {self.interface(k): v for k, v in sorted(self.per_interface.items())}
        return {"file": self.path, **kept, "packets": self.count, "bytes": self.bytes, "start": when(self.first),
                "end": when(self.last), "seconds": round(self.duration, 3), "flows": len(self.flows),
                "link": {LINKTYPES.get(k, str(k)): v for k, v in self.linktypes.items()},
                "protocols": dict(self.protocols.most_common()), "talkers": dict(self.talkers.most_common(10)),
                "dns_questions": sum(1 for q in self.dns if q[4] is None),
                "dns_answers": sum(1 for q in self.dns if q[4] is not None), "names": len(self.names),
                "messages": dict(self.message_counts), "handshakes": len(self.handshakes), "devices": len(self.devices),
                "cut_short": self.truncated, "undecoded": self.undecoded}

    def to_dict(self) -> dict[str, Any]:
        return {"summary": self.summary(), "findings": [f.to_dict() for f in self.findings], "flows": [f.to_dict() for f in self.flows],
                "dns": [{"t": round(t, 6), "client": c, "name": n, "type": ty, "answers": a}
                        for t, c, n, ty, a in self.dns],
                "names": [{"t": round(t, 6), "client": c, "server": s, "how": h, "name": n}
                          for t, c, s, h, n in self.names],
                "handshakes": [h.to_dict() for h in self.handshakes], "devices": [d.to_dict() for d in self.devices],
                "messages": [m.to_dict() for m in self.messages]}

    def text(self, top: int = 15) -> str:
        s = self.summary()
        lines = [f"{s['packets']:,} packets, {s['bytes']:,} bytes over {s['seconds']:g}s"
                 + (f" ({s['start']} to {s['end']})" if s["start"] else ""),
                 "Protocols: " + ", ".join(f"{k} {v:,}" for k, v in self.protocols.most_common(12))]
        if self.filter:
            lines.insert(1, f"Filter: {self.filter} (left out {self.left_out:,} other packets)")
        if len(self.per_interface) > 1:
            lines.append("Interfaces: " + ", ".join(f"{self.interface(k)} {v:,}" for k, v in self.per_interface.most_common()))
        if self.truncated:
            lines.append(f"{self.truncated:,} packets were captured cut short (a snap length)")
        if self.findings:
            lines += ["", f"Worth a look ({len(self.findings):,})"]
            lines += [f"  {f.level:<8} {f.title}" for f in self.findings[:top]]
            if len(self.findings) > top:
                lines.append(f"  ... and {len(self.findings) - top:,} more")
        lines += ["", f"Biggest flows (of {len(self.flows):,})"]
        for f in self.flows[:top]:
            lines.append(f"  {f.proto:<5} {f.a:<24} ↔ {f.b:<24} {f.app:<8} {f.packets:>7,} pk {f.bytes:>12,} B"
                         + (f"  {', '.join(sorted(f.names))}" if f.names else ""))
        if self.names:
            lines += ["", "Sites (TLS names and HTTP hosts)"]
            seen = Counter(n for _t, _c, _s, _h, n in self.names)
            lines += [f"  {n}  ×{k}" for n, k in seen.most_common(top)]
        if self.messages:
            lines += ["", "Messages (" + ", ".join(f"{k} {v:,}" for k, v in self.message_counts.most_common()) + ")"]
            said = Counter((m.message.protocol.name, m.message.info) for m in self.messages)
            lines += [f"  {name:<8} {info}  ×{k}" for (name, info), k in said.most_common(top)]
        if self.handshakes:
            lines += ["", "Programs, by how they start (JA4, or HASSH for SSH)"]
            kinds: dict[tuple[str, str, str], Counter] = {}
            for h in self.handshakes:
                if h.fingerprint:
                    kinds.setdefault((h.via, h.fingerprint, h.client_software), Counter())[h.name] += 1
            for (via, print_, software), where in sorted(kinds.items(), key=lambda x: -sum(x[1].values()))[:top]:
                lines.append(f"  {via:<4} {print_}  ×{sum(where.values())}  {software}{', ' if software else ''}"
                             "to " + ", ".join(n or "(no name)" for n, _k in where.most_common(3))
                             + (f" and {len(where) - 3} more" if len(where) > 3 else ""))
        if self.devices:
            lines += ["", "Devices, by their own account"]
            for d in self.devices[:max(top, 40)]:
                x = d.to_dict()
                lines.append(f"  {x['mac'] or '?':<17}  {', '.join(x['addresses'][:3]) or '?':<16}  "
                             + "; ".join(t for t in (", ".join(x["names"][:3]), ", ".join(x["kinds"]), d.vendor) if t))
        if self.dns:
            lines += ["", "Looked up (DNS)"]
            asked = [q for q in self.dns if q[4] is None] or self.dns       # questions (answers if only those)
            seen = Counter((n, ty) for _t, _c, n, ty, _a in asked)
            lines += [f"  {n} {ty}  ×{k}" for (n, ty), k in seen.most_common(top)]
        return "\n".join(lines) + "\n"


class Reassembler:
    """Puts packets back together that were split on the way (IP fragments). :meth:`add` each packet;
    it gives back the whole one when its last piece comes. It holds at most ``limit`` unfinished
    packets, each for ``seconds`` of the capture's time."""

    def __init__(self, limit: int = 1024, seconds: float = 30.0):
        self.limit, self.seconds = limit, seconds
        self._waiting: dict[tuple, tuple[float, dict[int, Piece]]] = {}
        self._ports: dict[tuple, tuple[int, int]] = {}

    def add(self, p: Packet, d: Decoded | None = None) -> Packet | None:
        """The packet itself if it wasn't split, the whole packet (as raw IP) if this was the last
        piece missing, or None if there's more to come."""
        d = decode(p) if d is None else d
        if d.piece is None:
            return p
        key = (d.src, d.dst, d.piece.number, d.piece.id)
        first, pieces = self._waiting.get(key, (p.t, {}))
        if abs(p.t - first) > self.seconds:                        # an old one that used the same number
            first, pieces = p.t, {}
            self._ports.pop(key, None)
            self._waiting.pop(key, None)
        if key not in self._waiting:
            while len(self._waiting) >= self.limit:
                self._waiting.pop(next(iter(self._waiting)))
            self._waiting[key] = (first, pieces)
        if d.piece.offset not in pieces or len(pieces[d.piece.offset].data) < len(d.piece.data):
            pieces[d.piece.offset] = d.piece
        if not d.piece.offset:
            while len(self._ports) >= self.limit:
                self._ports.pop(next(iter(self._ports)))
            self._ports[key] = (d.sport, d.dport)
        body = self._join(pieces)
        if body is None:
            return None
        del self._waiting[key]
        a, b = ipaddress.ip_address(d.src).packed, ipaddress.ip_address(d.dst).packed
        if d.ip == 4:
            head = struct.pack("!BBHHHBBH", 0x45, 0, 20 + len(body), d.piece.id, 0, 64, d.piece.number, 0)
        else:
            head = struct.pack("!IHBB", 6 << 28, len(body), d.piece.number, 64)
        data = head + a + b + body
        return Packet(p.t, data, 101, len(data), p.interface)

    def ports(self, d: Decoded) -> tuple[int, int]:
        """The ports a piece belongs to: only the first one carries them, so ``(0, 0)`` until it's been seen."""
        if d.piece is None:
            return d.sport, d.dport
        return self._ports.get((d.src, d.dst, d.piece.number, d.piece.id), (d.sport, d.dport))

    @staticmethod
    def _join(pieces: dict[int, Piece]) -> bytes | None:
        out = bytearray()
        for offset in sorted(pieces):
            q = pieces[offset]
            if offset > len(out) or len(q.data) < q.size:          # a hole, or a piece captured cut short
                return None
            out += q.data[len(out) - offset:]                      # what an earlier piece gave stands
            if not q.more:
                return bytes(out) if len(out) <= 65515 else None
        return None


def _line(text: str) -> str:
    """Text from the network, on one line and with nothing in it to steer the terminal."""
    from .sockets import printable
    return printable(text.encode("utf-8", "replace")).replace("\n", " ")


class Summarizer:
    """Sums packets up one at a time (for a capture still being made): :meth:`add` each packet,
    :meth:`result` for the :class:`Capture` so far. Safe to read from another thread. With a
    ``filter``, packets it doesn't keep are only counted (``left_out``)."""

    def __init__(self, path: str = "", keep: int = MAX_PACKETS, filter: "str | Filter" = "",
                 protocols: "Iterable[Protocol | str | Path]" = ()):
        import threading
        from .dissect import Dissector, with_built_in
        known = with_built_in(protocols)
        if isinstance(filter, str):
            from .filters import parse_filter
            filter = parse_filter(filter, protocols=known)
        own = {p.name for p in filter.protocols}     # as the filter knows them, if it was read elsewhere
        self._dissector = Dissector([*filter.protocols, *(p for p in known if p.name not in own)])
        self.filter = filter
        self.cap = Capture(path, filter=str(filter))
        self.keep = keep
        self._pieces = Reassembler()
        from .decoders import Watcher
        self._watcher = Watcher()
        self.cap.handshakes = self._watcher.handshakes
        from .expert import Expert
        self._expert = self.cap._expert = Expert()
        self._flows: dict[tuple, Flow] = {}
        self.lock = threading.Lock()

    def add(self, p: Packet) -> Decoded:
        with self.lock:
            return self._add(p)

    def result(self) -> Capture:
        """The capture so far (flows biggest first)."""
        with self.lock:
            self.cap.flows = sorted(self._flows.values(), key=lambda f: -f.bytes)
            self.cap.devices = self._watcher.devices
            return self.cap

    def findings(self) -> list[Finding]:
        """What's worth a look so far."""
        with self.lock:
            self.cap.devices = self._watcher.devices
            return self.cap.findings

    def _add(self, p: Packet) -> Decoded:
        cap, flows = self.cap, self._flows
        d = decode(p)
        whole = self._pieces.add(p, d) if d.piece is not None else p
        full = d if whole is p else decode(whole) if whole is not None else None
        if full is not None and full.proto in ("tcp", "udp"):        # before the filter, which may look inside messages
            full.messages = d.messages = self._dissector.add(full)
        if self.filter and not self.filter(d):
            cap.left_out += 1
            return d
        cap.count += 1
        cap.bytes += p.length
        cap.linktypes[p.linktype] += 1
        cap.per_interface[p.interface] += 1
        if p.length > len(p.data):
            cap.truncated += 1
        if p.t:
            cap.first = p.t if cap.first is None else min(cap.first, p.t)
            cap.last = p.t if cap.last is None else max(cap.last, p.t)
        if len(cap.packets) < self.keep:
            cap.packets.append((p, d))
        if not d.proto:
            cap.undecoded += 1
            cap.protocols["other"] += 1
            return d
        cap.protocols[d.proto] += 1
        if d.ip:
            cap.protocols[f"ipv{d.ip}"] += 1
        if not d.src:
            return d
        cap.talkers[d.src] += p.length
        sport, dport = (d.sport, d.dport) if d.piece is None else self._pieces.ports(d)
        src, dst = _end(d.src, sport, d.proto), _end(d.dst, dport, d.proto)
        key = (d.proto,) + tuple(sorted((src, dst)))
        f = flows.get(key)
        if f is None:
            f = flows[key] = Flow(d.proto, src, dst, first=p.t, last=p.t)
            if d.proto == "tcp" and d.flags == "SA":           # we saw the answer first: the other side started it
                f.a, f.b = dst, src
        f.packets += 1
        f.bytes += p.length
        f.last = max(f.last, p.t)
        f.first = min(f.first, p.t) if f.first else p.t
        if src == f.a:
            f.a_bytes += p.length
        else:
            f.b_bytes += p.length
        if d.flags:
            f.flags.update(c for c in d.flags if c in "SFR")
        if d.messages:
            f.kit = d.messages[0].protocol.name
            cap.protocols[f.kit] += 1
            for m in d.messages:
                cap.message_counts[m.protocol.name] += 1
                if len(cap.messages) < MAX_MESSAGES:
                    cap.messages.append(Heard(p.t, src, dst, cap.count, m))
        if full is None:                             # the rest of it is still to come
            return d
        self._carried(p, full, f, src, dst)
        return d

    def _carried(self, p: Packet, d: Decoded, f: Flow, src: str, dst: str) -> None:
        """Note the names in what a whole packet carries."""
        from .dns import DnsError, parse_message
        from .sockets import printable
        cap, pl, t = self.cap, d.payload, p.t
        self._expert.add(p, d, src, dst, f.a)
        before = len(cap.handshakes)
        f.seen = self._watcher.add(p, d, src, dst) or f.seen
        if len(cap.handshakes) > before and f.seen in ("quic", "tls"):
            h = cap.handshakes[-1]
            here = h.via == "tls" and tls_server_name(pl)          # noted below, as before
            if h.name and not here and h.name not in f.names:
                cap.names.append((t, d.src, d.dst, h.via, h.name))
                f.names.add(h.name)
            if h.via == "quic" or h.name and not here:
                cap.protocols[h.via] += 1
        if not pl:
            return
        if d.proto == "udp" and (53 in (d.sport, d.dport) or 5353 in (d.sport, d.dport)):
            try:
                m = parse_message(pl)
            except (DnsError, struct.error, IndexError):
                return
            if 5353 in (d.sport, d.dport):
                self._watcher.mdns(p, d, m)
            else:
                self._expert.dns(p, d, m)
            if m.questions:
                name, qtype = m.questions[0]
                name = _line(name)
                if not m.qr:
                    cap.dns.append((t, d.src, name.rstrip("."), qtype, None))
                else:
                    cap.dns.append((t, d.dst, name.rstrip("."), qtype, [_line(r.text) for r in m.answers]))
            cap.protocols["dns"] += 1
        elif d.proto == "tcp":
            sni = printable(tls_server_name(pl).encode())
            if sni:
                cap.names.append((t, d.src, d.dst, "tls", sni))
                f.names.add(sni)
                cap.protocols["tls"] += 1
                return
            if pl[:14] == b"PRI * HTTP/2.0":
                f.seen = "http2"
                cap.protocols["http2"] += 1
            req = http_request(pl)
            if req:
                f.seen = "http"
                req = tuple(printable(x.encode()) for x in req)
                cap.names.append((t, d.src, d.dst, "http", req[2] + req[1] if req[2] else req[1]))
                if req[2]:
                    f.names.add(req[2])
                cap.protocols["http"] += 1


def summarize(source: Iterable[Packet], path: str = "", keep: int = MAX_PACKETS,
              filter: "str | Filter" = "",
              protocols: "Iterable[Protocol | str | Path]" = ()) -> Capture:
    """Sum packets up into a :class:`Capture`: all of them, or those the ``filter`` keeps."""
    s = Summarizer(path, keep, filter, protocols)
    for p in source:
        s._add(p)
    return s.result()


def read(path: str | Path, keep: int = MAX_PACKETS, filter: "str | Filter" = "",
              protocols: "Iterable[Protocol | str | Path]" = ()) -> Capture:
    """Read and sum up a capture file: all of it, or only the packets a ``filter`` keeps
    (``"tcp port 443 and not net 10.0.0.0/8"``; see :func:`~hearthglyph.bench.filters.parse_filter`).

    :param protocols: described protocols to look for as well as the built-in ones, or their files
        (see :mod:`hearthglyph.bench.dissect`)
    :raises PcapError: it isn't a capture, or it's damaged
    :raises StorageError: it can't be read
    :raises HearthValueError: the filter can't be read
    """
    p = Path(path)
    try:
        with p.open("rb") as f:
            return _read(f, str(p), keep, filter, protocols)
    except PcapError:
        raise
    except OSError as e:
        raise StorageError(f"couldn't read {p.name}: {e.strerror or e}", cause=e, path=str(p)) from e


def read_bytes(data: bytes, keep: int = MAX_PACKETS, filter: "str | Filter" = "",
              protocols: "Iterable[Protocol | str | Path]" = ()) -> Capture:
    """Sum up a capture held in memory."""
    import io
    return _read(io.BytesIO(data), "", keep, filter, protocols)


def _read(f: BinaryIO, path: str, keep: int, filter: "str | Filter",
          protocols: "Iterable[Protocol | str | Path]") -> Capture:
    names: list[str] = []
    cap = summarize(packets(f, names), path, keep, filter, protocols)
    cap.interfaces = names
    return cap


# --------------------------------------------------------------- writing
class PcapWriter:
    """Writes packets to a classic pcap file as they come (for a live capture)."""

    def __init__(self, path: str | Path, linktype: int = 1, snaplen: int = 65535):
        self.path = Path(path)
        try:
            self.f = self.path.open("wb")
        except OSError as e:
            raise StorageError(f"couldn't write {self.path.name}: {e.strerror or e}", cause=e, path=str(path)) from e
        self.f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, snaplen, linktype))
        self.count = 0

    def write(self, p: Packet) -> None:
        sec = int(p.t)
        usec = min(999_999, int(round((p.t - sec) * 1e6)))
        self.f.write(struct.pack("<IIII", sec, usec, len(p.data), p.length) + p.data)
        self.count += 1

    def close(self) -> None:
        self.f.close()


class PcapngWriter:
    """Writes packets to a pcapng file as they come, saying which interface each came from.

    :param interfaces: their names, as ``Packet.interface`` numbers them (more can be added while it's written)
    """

    def __init__(self, path: str | Path, interfaces: list[str] | None = None, snaplen: int = 262144):
        self.path = Path(path)
        self.names = [] if interfaces is None else interfaces
        self.snaplen = snaplen
        self._known: dict[tuple[int, int], int] = {}                 # (interface, link type) to its number in the file
        try:
            self.f = self.path.open("wb")
        except OSError as e:
            raise StorageError(f"couldn't write {self.path.name}: {e.strerror or e}", cause=e, path=str(path)) from e
        self._block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
        self.count = 0

    def _block(self, kind: int, body: bytes) -> None:
        size = 12 + len(body)
        self.f.write(struct.pack("<II", kind, size) + body + struct.pack("<I", size))

    def write(self, p: Packet) -> None:
        key = (p.interface, p.linktype)
        number = self._known.get(key)
        if number is None:
            number = self._known[key] = len(self._known)
            name = (self.names[p.interface] if p.interface < len(self.names) else f"interface {p.interface}").encode("utf-8")[:255]
            self._block(1, struct.pack("<HHI", p.linktype, 0, self.snaplen) + struct.pack("<HH", 2, len(name)) + name
                        + bytes(-len(name) % 4) + bytes(4))
        us = max(0, int(round(p.t * 1e6)))
        self._block(6, struct.pack("<IIIII", number, us >> 32, us & 0xFFFFFFFF, len(p.data), p.length) + p.data + bytes(-len(p.data) % 4))
        self.count += 1

    def close(self) -> None:
        self.f.close()


_SIZES = {"kb": 1000, "mb": 1000 ** 2, "gb": 1000 ** 3}
_TIMES = {"s": 1, "min": 60, "h": 3600, "d": 86400}


def parse_rotate(text: str) -> tuple[int | None, float | None]:
    """How often to start a new file, as ``(bytes, seconds)``: ``100MB``, ``1h``, or both with a comma between."""
    size: int | None = None
    seconds: float | None = None
    for part in text.split(","):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([a-z]+)\s*", part.lower())
        n = float(m[1]) if m else 0
        if m and m[2] in _SIZES and n and size is None:
            size = max(1, int(n * _SIZES[m[2]]))
        elif m and m[2] in _TIMES and n and seconds is None:
            seconds = n * _TIMES[m[2]]
        else:
            raise HearthValueError(f"{part.strip() or 'nothing'} isn't a size or a time", hint="like 100MB, 1GB, 30min, 1h or 1d, or both: 100MB,1h")
    return size, seconds


class RotatingWriter:
    """Writes packets to one file after another: ``day.pcap`` becomes ``day-00001-20261228T093000Z.pcap`` and so on,
    named by when each begins.

    :param make: opens a file to write to, from its path: :class:`PcapWriter` or :class:`PcapngWriter`
    :param size: start a new one before this many bytes would be passed
    :param seconds: start a new one when this much time has gone by in it
    :param keep: how many to keep; the oldest that this writer made are deleted, and nothing else is
    """

    def __init__(self, path: str | Path, make: Callable[[str], PcapWriter | PcapngWriter] = PcapWriter,
                 size: int | None = None, seconds: float | None = None, keep: int | None = None):
        self.path, self.make, self.size, self.seconds, self.keep = Path(path), make, size, seconds, keep
        self.files: list[Path] = []
        self.count = self._made = 0
        self._began = 0.0
        self._f: PcapWriter | PcapngWriter | None = None

    def write(self, p: Packet) -> None:
        f = self._f
        if f is None or f.count and (self.size is not None and f.f.tell() + len(p.data) + 36 > self.size
                                     or self.seconds is not None and p.t - self._began >= self.seconds):
            f = self._next(p.t)
        f.write(p)
        self.count += 1

    def _next(self, t: float) -> PcapWriter | PcapngWriter:
        if self._f is not None:
            self._f.close()
        self._made += 1
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(t))
        path = self.path.with_name(f"{self.path.stem}-{self._made:05}-{stamp}{self.path.suffix or '.pcap'}")
        self._f = self.make(str(path))
        self._began = t
        self.files.append(path)
        while self.keep is not None and len(self.files) > self.keep:
            try:
                self.files[0].unlink(missing_ok=True)
            except OSError:                          # open in another program, on Windows: it's left behind
                pass
            del self.files[0]
        return self._f

    def close(self) -> None:
        if self._f is not None:
            self._f.close()


def write_pcap(path: str | Path, items: Iterable[tuple[float, bytes]], linktype: int = 1) -> None:
    """Write packets (``(time, bytes)``) as a classic pcap file."""
    out = bytearray(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, linktype))
    for t, data in items:
        sec = int(t)
        out += struct.pack("<IIII", sec, int(round((t - sec) * 1e6)), len(data), len(data)) + data
    try:
        Path(path).write_bytes(bytes(out))
    except OSError as e:
        raise StorageError(f"couldn't write {Path(path).name}: {e.strerror or e}", cause=e, path=str(path)) from e


def _sum16(data: bytes) -> int:
    if len(data) % 2:
        data += b"\x00"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def build(src: str, dst: str, proto: str = "tcp", sport: int = 0, dport: int = 0, payload: bytes = b"",
          flags: str = "PA", ethernet: bool = True, seq: int = 1, ack: int = 1) -> bytes:
    """A packet made by hand (IPv4 or IPv6, TCP, UDP or ICMP echo), in an Ethernet frame unless
    ``ethernet=False``: for tests, and for making a capture to try things on."""
    a, b = ipaddress.ip_address(src), ipaddress.ip_address(dst)
    if a.version != b.version:
        raise HearthValueError("both addresses must be IPv4, or both IPv6")
    if proto == "tcp":
        bits = sum(bit for bit, c in _TCP_FLAGS if c in flags)
        l4 = struct.pack("!HHIIBBHHH", sport, dport, seq & 0xFFFFFFFF, ack & 0xFFFFFFFF if "A" in flags else 0,
                         5 << 4, bits, 65535, 0, 0) + payload
        num = 6
    elif proto == "udp":
        l4 = struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload
        num = 17
    elif proto == "icmp":
        body = struct.pack("!BBHHH", 8, 0, 0, 1, 1) + payload
        l4 = body[:2] + struct.pack("!H", _sum16(body)) + body[4:]
        num = 1 if a.version == 4 else 58
    else:
        raise HearthValueError(f"can't build {proto} packets")
    if a.version == 4:
        hdr = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(l4), 1, 0, 64, num, 0, a.packed, b.packed)
        ip = hdr[:10] + struct.pack("!H", _sum16(hdr)) + hdr[12:] + l4
        etype = 0x0800
    else:
        ip = struct.pack("!IHBB", 6 << 28, len(l4), num, 64) + a.packed + b.packed + l4
        etype = 0x86DD
    if not ethernet:
        return ip
    return bytes.fromhex("020000000002") + bytes.fromhex("020000000001") + struct.pack("!H", etype) + ip
