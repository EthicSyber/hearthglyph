"""Finding the devices on your own network: what's there, what it's called and how it answered. Works
without administrator rights, on macOS, Linux and Windows.

::

    for net in local_networks():                      # the networks this computer is on
        print(net.name, net.address, net.network)

    scan = discover("192.168.1.0/24")                 # or "192.168.1.1-50", "nas.local", or nothing: this network
    for host in scan.found:
        print(host.address, host.name, host.mac, sorted(host.how))

    scanner = Scanner(parse_targets(["192.168.1.0/24"]), pace=50)
    scanner.start()                                   # in the background; scanner.so_far() is what's found

Devices are asked in several ways, because many ignore some of them: a ping; the system's own table of
neighbours (nothing on your network can be talked to without giving its hardware address, so even a silent
computer shows up there); mDNS and UPnP, where devices say what they are; and Windows' names. Addresses
beyond your network segment have no neighbour table, so those that don't answer a ping get a TCP connection
to a few common ports instead (:data:`KNOCKS`).

Everything goes out at a set ``pace``. Only scan networks that are yours, or that you have permission to
test: :func:`outside` says which addresses aren't private, and the command line asks for ``--mine`` for those.
"""
from __future__ import annotations

import errno
import html
import http.client
import ipaddress
import os
import re
import selectors
import socket
import struct
import sys
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol, Sequence
from urllib.parse import urlsplit

from ..errors import HearthglyphException, HearthOSError, HearthValueError
from .decoders import _clean, mdns_names
from .dns import _encode_name, parse_message, query, reverse_name, system_resolvers
from .ip import IpError, parse
from .ports import _run

__all__ = ["ScanError", "LocalNetwork", "Host", "Scan", "Scanner", "Heard", "Asker", "Wire", "discover", "local_networks",
           "neighbours", "gateway", "parse_targets", "outside", "parse_ifconfig", "parse_arp", "parse_proc_arp",
           "netbios_names", "upnp_answer", "KNOCKS", "MAX_ADDRESSES", "MAX_PACE"]

#: The most addresses in one scan.
MAX_ADDRESSES = 4096
#: The most questions a second.
MAX_PACE = 1000
#: The TCP ports tried on an address that isn't on this network segment and doesn't answer a ping.
KNOCKS = (443, 80, 22, 445)

_AT_ONCE = 128                                        # connections waited on together
_SHARED = 8                                           # a hardware address answering for more than this is a stand-in
_LONGEST = 80                                         # characters kept of anything a device says of itself


class ScanError(HearthOSError):
    """A scan that couldn't start, such as one from a computer that's on no network."""


# ------------------------------------------------------------- this computer
@dataclass(frozen=True)
class LocalNetwork:
    """A network this computer is on: the interface's ``name``, this computer's ``address`` and hardware
    address (``mac``, when the system says) there, and the ``network``. ``main`` is the one used for the
    internet, and ``router`` its way out."""
    name: str
    address: str
    network: ipaddress.IPv4Network
    mac: str = ""
    main: bool = False
    router: str = ""

    @property
    def target(self) -> str:
        """What to scan for this network: all of it, or for a very big one the 256 addresses around this computer."""
        if self.network.num_addresses <= MAX_ADDRESSES:
            return str(self.network)
        return str(ipaddress.ip_network(f"{self.address}/24", strict=False))

    def to_dict(self) -> dict[str, Any]:
        return {"interface": self.name, "address": self.address, "network": str(self.network), "mac": self.mac,
                "main": self.main, "router": self.router}


def _mac(text: str) -> str:
    """A hardware address written the usual way (macOS leaves out leading zeros), or nothing for one that
    isn't a single device's."""
    parts = re.split(r"[:-]", text.strip())
    if len(parts) != 6 or not all(re.fullmatch(r"[0-9a-fA-F]{1,2}", p) for p in parts):
        return ""
    raw = bytes(int(p, 16) for p in parts)
    return "" if raw[0] & 1 or not any(raw) else raw.hex(":")


def _network(address: str, prefix: "int | str") -> ipaddress.IPv4Network | None:
    try:
        return ipaddress.IPv4Network(f"{address}/{prefix}", strict=False)
    except ValueError:
        return None


def parse_ifconfig(text: str) -> list[LocalNetwork]:
    """Read ``ifconfig`` output (macOS and the BSDs)."""
    out: list[LocalNetwork] = []
    name = mac = ""
    up = False
    for line in text.splitlines():
        m = re.match(r"(\S+?): flags=\w+<([^>]*)>", line)
        if m:
            name, mac, up = m.group(1), "", "UP" in m.group(2).split(",")
            continue
        words = line.split()
        if words[:1] == ["ether"] and len(words) > 1:
            mac = _mac(words[1])
        elif words[:1] == ["inet"] and "netmask" in words[:-1] and up:
            mask = words[words.index("netmask") + 1]
            try:
                dotted = str(ipaddress.IPv4Address(int(mask, 16))) if mask.startswith("0x") else mask
            except ValueError:
                continue
            net = _network(words[1], dotted)
            if net is not None:
                out.append(LocalNetwork(name, words[1], net, mac))
    return out


def _linux_networks() -> list[LocalNetwork]:
    import fcntl
    out = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _i, name in socket.if_nameindex():
            ask = struct.pack("256s", name.encode()[:15])
            try:
                address = socket.inet_ntoa(fcntl.ioctl(s, 0x8915, ask)[20:24])          # SIOCGIFADDR
                mask = socket.inet_ntoa(fcntl.ioctl(s, 0x891B, ask)[20:24])             # SIOCGIFNETMASK
            except OSError:                                                             # no IPv4 address
                continue
            try:
                mac = _mac(Path(f"/sys/class/net/{name}/address").read_text("utf-8"))
            except OSError:
                mac = ""
            net = _network(address, mask)
            if net is not None:
                out.append(LocalNetwork(name, address, net, mac))
    return out


def _windows_table(function: str) -> bytes:
    """One of Windows' network tables, as it gives it."""
    import ctypes
    ask = getattr(ctypes.WinDLL("iphlpapi"), function)               # type: ignore[attr-defined]
    size = ctypes.c_ulong(0)
    ask(None, ctypes.byref(size), 0)
    for _ in range(4):                                               # it can grow between the two calls
        buf = ctypes.create_string_buffer(max(4, size.value))
        got = ask(buf, ctypes.byref(size), 0)
        if got == 0:
            return buf.raw
        if got != 122:                                               # not "that's too small"
            break
    return b""


def _rows(table: bytes) -> list[bytes]:
    """The rows of a Windows address or neighbour table: 24 bytes each, after how many there are."""
    if len(table) < 4:
        return []
    n = min(struct.unpack_from("<I", table)[0], (len(table) - 4) // 24)
    return [table[4 + i * 24:28 + i * 24] for i in range(n)]


def _windows_networks(table: bytes) -> list[LocalNetwork]:
    out = []
    for row in _rows(table):
        address, mask = socket.inet_ntoa(row[:4]), socket.inet_ntoa(row[8:12])
        index, state = struct.unpack_from("<I", row, 4)[0], struct.unpack_from("<H", row, 22)[0]
        net = _network(address, mask)
        if net is None or address == "0.0.0.0" or state & 0x48:      # disconnected, or being removed
            continue
        try:
            name = socket.if_indextoname(index)
        except (OSError, AttributeError):
            name = f"interface {index}"
        out.append(LocalNetwork(name, address, net))
    return out


def _windows_neighbours(table: bytes) -> dict[str, str]:
    out = {}
    for row in _rows(table):
        size, kind = struct.unpack_from("<I", row, 4)[0], struct.unpack_from("<I", row, 20)[0]
        mac = _mac(row[8:14].hex(":")) if size == 6 and kind != 2 else ""         # 2: no longer valid
        if mac:
            out[socket.inet_ntoa(row[16:20])] = mac
    return out


def _way_out() -> str:
    """This computer's address on the network it reaches the internet by (nothing is sent to find out)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return str(s.getsockname()[0])
        except OSError:
            return ""


def gateway() -> str:
    """The address of the router this computer reaches the internet by, or nothing."""
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/net/route").read_text("utf-8").splitlines()[1:]:
                f = line.split()
                if len(f) > 7 and f[1] == f[7] == "00000000" and int(f[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("=I", int(f[2], 16)))
        elif sys.platform == "win32":
            import ctypes
            row = ctypes.create_string_buffer(56)
            dest = struct.unpack("=I", socket.inet_aton("192.0.2.1"))[0]
            ask = ctypes.WinDLL("iphlpapi").GetBestRoute             # type: ignore[attr-defined]
            if ask(ctypes.c_ulong(dest), ctypes.c_ulong(0), row) == 0:
                return socket.inet_ntoa(row.raw[12:16])
        else:
            m = re.search(r"gateway: (\d+\.\d+\.\d+\.\d+)", _run(["route", "-n", "get", "default"]))
            return m.group(1) if m else ""
    except (OSError, ValueError, AttributeError):
        pass
    return ""


def local_networks() -> list[LocalNetwork]:
    """The IPv4 networks this computer is on, the one used for the internet first. Leaves out this computer's
    own loopback, and links with nobody else on them."""
    try:
        if sys.platform.startswith("linux"):
            found = _linux_networks()
        elif sys.platform == "win32":
            found = _windows_networks(_windows_table("GetIpAddrTable"))
        else:
            found = parse_ifconfig(_run(["ifconfig"]))
    except (OSError, AttributeError):
        found = []
    mine, router = _way_out(), gateway()
    out = [replace(n, main=n.address == mine,
                   router=router if router and ipaddress.IPv4Address(router) in n.network else "")
           for n in found if not n.network.is_loopback and n.network.prefixlen < 32]
    return sorted(out, key=lambda n: (not n.main, n.name))


# ---------------------------------------------------------------- neighbours
def parse_proc_arp(text: str) -> dict[str, str]:
    """Read Linux's ``/proc/net/arp``: address to hardware address, for those that answered."""
    out = {}
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) >= 4 and int(f[2], 16) & 2 and _mac(f[3]):
            out[f[0]] = _mac(f[3])
    return out


def parse_arp(text: str) -> dict[str, str]:
    """Read ``arp -an`` output (macOS and the BSDs): address to hardware address."""
    out = {}
    for m in re.finditer(r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-fA-F:]+)", text):
        mac = _mac(m.group(2))
        if mac:
            out[m.group(1)] = mac
    return out


def neighbours() -> dict[str, str] | None:
    """The devices this computer has talked to lately on its own networks: address to hardware address.
    None if the system won't say."""
    try:
        if sys.platform.startswith("linux"):
            return parse_proc_arp(Path("/proc/net/arp").read_text("utf-8"))
        if sys.platform == "win32":
            return _windows_neighbours(_windows_table("GetIpNetTable"))
    except (OSError, ValueError, AttributeError):
        return None
    text = _run(["arp", "-an"])
    return parse_arp(text) if text else None


# ------------------------------------------------------------------- targets
def parse_targets(texts: Iterable[str]) -> list[str]:
    """The addresses to scan, each once, from networks (``192.168.1.0/24``), ranges (``192.168.1.1-50``),
    addresses and names. A network's own address and its broadcast address are left out.

    :raises HearthValueError: something isn't one of those, or there are more than :data:`MAX_ADDRESSES`
    """
    out: dict[str, None] = {}
    for text in texts:
        try:
            q = parse(text)
            if q.disguised:
                raise IpError(f"{text!r} isn't an address, a network or a range")
        except IpError as e:
            if not re.fullmatch(r"[\w-]*[^\W\d][\w-]*(\.[\w-]+)*\.?", text.strip()):
                raise HearthValueError(e.message, hint="like 192.168.1.0/24, 192.168.1.1-50 or nas.local") from None
            try:
                infos = socket.getaddrinfo(text.strip(), None, socket.AF_INET)
            except (OSError, UnicodeError):
                raise HearthValueError(f"there's no such host as {text.strip()}") from None
            out[str(infos[0][4][0])] = None
            continue
        first = q.start or q.address or (q.network.network_address if q.network else None)
        if first is None or first.version != 4:
            raise HearthValueError(f"{text.strip()}: only IPv4 addresses can be scanned",
                                   hint="an IPv6 network has too many addresses to try them all")
        if q.kind == "network" and q.network is not None:
            lo, hi = int(q.network.network_address), int(q.network.broadcast_address)
            if q.network.prefixlen < 31:
                lo, hi = lo + 1, hi - 1
        else:
            lo, hi = int(first), int(q.end or first)
        if hi - lo + 1 + len(out) > MAX_ADDRESSES:
            raise HearthValueError(f"{text.strip()} is too much at once: at most {MAX_ADDRESSES:,} addresses",
                                   hint="scan a part of it, such as a /24")
        for n in range(lo, hi + 1):
            a = ipaddress.IPv4Address(n)
            if a.is_multicast or a.is_unspecified or a.is_reserved:
                raise HearthValueError(f"{a} isn't one device's address")
            out[str(a)] = None
    return list(out)


def outside(addresses: Iterable[str]) -> list[str]:
    """Those of ``addresses`` that aren't this computer or on a private network: only scan them if they're
    yours, or you have permission to."""
    def own(a: ipaddress.IPv4Address) -> bool:
        return a.is_private or a.is_loopback or a.is_link_local
    return [a for a in addresses if not own(ipaddress.IPv4Address(a))]


# ------------------------------------------------------------ what's been heard
@dataclass
class Heard:
    """An answer from ``address``. ``how`` is ``ping``, ``port``, ``mdns``, ``upnp`` or ``windows`` (its name
    service); the rest is what it said: its ``names``, what ``kinds`` of thing it is, its ``software``, the
    ``port`` that accepted a connection, the ``location`` of its UPnP description, and the mDNS ``services``
    worth asking about."""
    address: str
    how: str
    ms: float | None = None
    mac: str = ""
    port: int = 0
    names: set[str] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)
    software: str = ""
    location: str = ""
    services: set[str] = field(default_factory=set)


#: Whose name to go by first
_NAMERS = ("mdns", "upnp", "windows", "dns")


@dataclass
class Host:
    """A device that was found. ``how`` holds the ways it answered: ``ping``, ``port`` (a TCP connection,
    accepted or refused), ``neighbour`` (it gave its hardware address), ``mdns``, ``upnp``, ``windows``.
    ``named`` holds its names by who gave them, ``ports`` those that accepted a connection, and ``quiet``
    means that it's only remembered: it was in the neighbour table before the scan and hasn't answered
    since, so it may be asleep or gone."""
    address: str
    mac: str = ""
    how: set[str] = field(default_factory=set)
    named: dict[str, str] = field(default_factory=dict)
    kinds: set[str] = field(default_factory=set)
    model: str = ""
    software: str = ""
    ms: float | None = None
    ports: set[int] = field(default_factory=set)
    here: bool = False
    router: bool = False
    quiet: bool = False

    @property
    def name(self) -> str:
        """What it's called, going by what it says itself before what the network's DNS says."""
        return next((self.named[k] for k in _NAMERS if self.named.get(k)), "")

    @property
    def made_up(self) -> bool:
        """Whether the hardware address was made up by the device, as phones do to stay private."""
        return bool(self.mac) and bool(int(self.mac[:2], 16) & 2)

    @property
    def what(self) -> str:
        """What it seems to be, in a few words."""
        first = ["this computer"] * self.here + ["router"] * self.router
        said = sorted(self.kinds - {"router"} if self.router else self.kinds)
        return ", ".join(first + ([self.model] if self.model else []) + said)

    def to_dict(self) -> dict[str, Any]:
        return {"address": self.address, "name": self.name, "names": dict(sorted(self.named.items())), "mac": self.mac,
                "private_mac": self.made_up, "what": self.what, "kinds": sorted(self.kinds), "model": self.model,
                "software": self.software, "ms": None if self.ms is None else round(self.ms, 1),
                "how": sorted(self.how), "ports": sorted(self.ports), "this_computer": self.here,
                "router": self.router, "quiet": self.quiet}

    def _copy(self) -> "Host":
        return replace(self, how=set(self.how), named=dict(self.named), kinds=set(self.kinds), ports=set(self.ports))


@dataclass
class Scan:
    """What a scan found: the ``hosts`` by address, how many addresses were ``asked``, when it ``started``
    (seconds since 1970), how long it took, and any ``notes``. ``finished`` is False for one stopped early."""
    asked: int = 0
    started: float = 0.0
    seconds: float = 0.0
    hosts: dict[str, Host] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    finished: bool = False

    @property
    def found(self) -> list[Host]:
        """The devices, in address order."""
        return sorted(self.hosts.values(), key=lambda h: int(ipaddress.IPv4Address(h.address)))

    def to_dict(self) -> dict[str, Any]:
        return {"started": round(self.started, 3), "seconds": round(self.seconds, 2), "asked": self.asked,
                "finished": self.finished, "notes": list(self.notes), "hosts": [h.to_dict() for h in self.found]}


# ------------------------------------------------------------ reading answers
def _short(text: "str | bytes") -> str:
    return " ".join(_clean(text).split())[:_LONGEST]


def _checksum(data: bytes) -> int:
    total = sum(struct.unpack(f"!{(len(data) + 1) // 2}H", data + b"\0" * (len(data) % 2)))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def _ping_packet(number: int, token: bytes) -> bytes:
    ident = struct.unpack("!H", token[:2])[0]
    head = struct.pack("!BBHHH", 8, 0, 0, ident, number & 0xFFFF)
    return struct.pack("!BBHHH", 8, 0, _checksum(head + token), ident, number & 0xFFFF) + token


def _is_pong(data: bytes, token: bytes) -> bool:
    if data[:1] and data[0] >> 4 == 4 and len(data) >= 28:           # macOS and raw sockets put the IP header first
        data = data[(data[0] & 15) * 4:]
    return data[:2] == b"\0\0" and data[8:] == token


_NETBIOS_ASK = struct.pack("!HHHHHH", 0x4847, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack("!HH", 0x21, 1)


def netbios_names(data: bytes) -> tuple[str, str, bool] | None:
    """Read a Windows (NetBIOS) name answer: the computer's name, its hardware address, and whether it shares
    files. None if it isn't one."""
    if len(data) < 57 or data[:2] != _NETBIOS_ASK[:2] or not data[2] & 0x80 or data[46:48] != b"\0\x21":
        return None
    count, at = data[56], 57
    name, files = "", False
    for _ in range(count):
        row = data[at:at + 18]
        if len(row) < 18:
            return None
        at += 18
        if not row[16] & 0x80:                                       # one computer's, not a group's
            if row[15] == 0 and not name:
                name = _short(row[:15].decode("cp437", "replace").rstrip(" \0"))
            files = files or row[15] == 0x20
    return name, _mac(data[at:at + 6].hex(":")) if len(data) >= at + 6 else "", files


_UPNP_KINDS = {"internetgatewaydevice": "router", "mediarenderer": "media player", "mediaserver": "media server",
               "printer": "printer", "digitalsecuritycamera": "camera", "zoneplayer": "Sonos", "dial": "TV or streamer"}
_UPNP_ASK = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\n"
             "ST: ssdp:all\r\n\r\n").encode("ascii")


def upnp_answer(data: bytes) -> dict[str, str] | None:
    """Read an answer to a UPnP search: its ``server``, ``location`` and ``kind`` (in plain words, or
    nothing). None if it isn't one."""
    lines = data[:8192].decode("utf-8", "replace").split("\r\n")
    if not re.match(r"HTTP/1\.\d 200\b", lines[0]):
        return None
    heads = {k.strip().lower(): v.strip() for k, sep, v in (line.partition(":") for line in lines[1:]) if sep}
    m = re.match(r"urn:[^:]+:(?:device|service):([^:]+)", heads.get("st", ""))
    return {"server": _short(heads.get("server", "")), "location": heads.get("location", "")[:500],
            "kind": _UPNP_KINDS.get(m.group(1).lower(), "") if m else ""}


def _description(address: str, location: str, timeout: float) -> tuple[str, str]:
    """A UPnP device's name and model, from the description it offers. Only ever fetched from the device itself."""
    url = urlsplit(location)
    if url.scheme != "http" or url.hostname != address:
        return "", ""
    conn = http.client.HTTPConnection(address, url.port or 80, timeout=timeout)
    try:
        conn.request("GET", (url.path or "/") + (f"?{url.query}" if url.query else ""), headers={"User-Agent": "hearthglyph"})
        text = conn.getresponse().read(65536).decode("utf-8", "replace")
    finally:
        conn.close()

    def tag(name: str) -> str:
        m = re.search(rf"<{name}>([^<]*)</{name}>", text)
        return _short(html.unescape(m.group(1))) if m else ""
    maker, model = tag("manufacturer"), tag("modelName")
    return tag("friendlyName"), model if model.lower().startswith(maker.lower()) else f"{maker} {model}".strip()


#: Asked for by name, as well as whatever services devices say there are
_ASKED = ("_services._dns-sd._udp", "_device-info._tcp", "_airplay._tcp", "_companion-link._tcp", "_googlecast._tcp",
          "_ipp._tcp", "_smb._tcp", "_ssh._tcp", "_http._tcp", "_hap._tcp", "_workstation._tcp", "_spotify-connect._tcp")


def _mdns_ask(names: Sequence[str]) -> bytes:
    out = bytearray(struct.pack("!HHHHHH", 0x4847, 0, len(names), 0, 0, 0))
    for name in names:
        _encode_name(name, out)
        out += struct.pack("!HH", 12, 1)                             # PTR
    return bytes(out)


def _mdns_answer(data: bytes, sender: str) -> list[Heard]:
    """What an mDNS answer says, and of whom: one device can speak for another that's asleep."""
    message = parse_message(data)
    names, kinds, addresses = mdns_names(message)
    services = set()
    for r in message.answers + message.additional:
        if r.type != "PTR":
            continue
        said = str(r.data).rstrip(".")
        if r.name.lower().startswith("_services._dns-sd."):
            services.add(said.lower())
        elif r.name.lower().rstrip(".").endswith(".in-addr.arpa") and said.lower().endswith(".local"):
            names.add(said[:-6])
            addresses.add(".".join(reversed(r.name.split(".")[:4])))
    v4 = {a for a in addresses if ":" not in a}
    who = sender if not v4 or sender in v4 else v4.pop() if len(v4) == 1 else ""
    if not message.qr or not who:
        return []
    return [Heard(who, "mdns", names={_short(n) for n in names}, kinds={_short(k) for k in kinds}, services=services)]


# ------------------------------------------------------------------- the wire
class Asker(Protocol):
    """What a :class:`Scanner` asks through: :class:`Wire`, or a pretend one with the same methods."""
    networks: list[LocalNetwork]
    can_ping: bool

    def ping(self, address: str) -> None: ...
    def nudge(self, address: str) -> None: ...
    def knock(self, address: str, port: int) -> bool: ...
    def call_out(self) -> None: ...
    def ask_mdns(self, names: Sequence[str]) -> None: ...
    def listen(self, wait: float) -> list[Heard]: ...
    def neighbours(self) -> dict[str, str] | None: ...
    def name_of(self, address: str) -> str: ...
    def describe(self, address: str, location: str) -> tuple[str, str]: ...
    def close(self) -> None: ...


class Wire:
    """The real network: sends the questions, and :meth:`listen` gives the answers. Not for sharing between
    threads, apart from :meth:`name_of` and :meth:`describe`."""

    def __init__(self, timeout: float = 1.5, networks: Sequence[LocalNetwork] | None = None):
        self.networks = local_networks() if networks is None else list(networks)
        self.timeout = timeout if sys.platform != "win32" else max(timeout, 2.5)      # Windows is slow to be refused
        self._sel = selectors.DefaultSelector()
        self._token = os.urandom(16)
        self._pinged: dict[str, float] = {}
        self._knocks: dict[socket.socket, tuple[str, int, float]] = {}
        self._mdns: list[socket.socket] = []
        self._upnp: list[socket.socket] = []
        self._ping = self._ping_socket()
        self.can_ping = self._ping is not None
        self._udp = self._udp_socket("", "windows")
        # the network's own DNS may know names; a public one can't, so it isn't told about your addresses
        near = [r for r in system_resolvers() if ipaddress.ip_address(r).is_private]
        self._resolver = near[0] if near else ""

    def _ping_socket(self) -> socket.socket | None:
        for kind in (socket.SOCK_DGRAM, socket.SOCK_RAW):            # a raw one needs administrator rights
            try:
                s = socket.socket(socket.AF_INET, kind, socket.IPPROTO_ICMP)
            except OSError:
                continue
            try:
                if sys.platform == "win32":
                    s.bind(("", 0))
            except OSError:
                s.close()
                continue
            s.setblocking(False)
            self._sel.register(s, selectors.EVENT_READ, "ping")
            return s
        return None

    def _udp_socket(self, address: str, what: str) -> socket.socket | None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((address, 0))
            if address:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255 if what == "mdns" else 2)
        except OSError:
            s.close()
            return None
        s.setblocking(False)
        self._sel.register(s, selectors.EVENT_READ, what)
        return s

    @staticmethod
    def _send(s: socket.socket | None, data: bytes, to: tuple[str, int]) -> None:
        if s is not None:
            try:
                s.sendto(data, to)
            except OSError:                                          # nobody there, or no room: it's asked twice
                pass

    def ping(self, address: str) -> None:
        """Send a ping."""
        self._pinged[address] = time.perf_counter()
        self._send(self._ping, _ping_packet(len(self._pinged), self._token), (address, 0))

    def nudge(self, address: str) -> None:
        """Ask for Windows' names. Whatever is there has to give its hardware address first, even if it ignores this."""
        self._send(self._udp, _NETBIOS_ASK, (address, 137))

    def knock(self, address: str, port: int) -> bool:
        """Start a TCP connection; False if too many are waiting already."""
        if len(self._knocks) >= _AT_ONCE:
            return False
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        except OSError:
            return False
        s.setblocking(False)
        started = time.perf_counter()
        got = s.connect_ex((address, port))
        if got not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK, errno.ECONNREFUSED, getattr(errno, "WSAEWOULDBLOCK", 0)):
            s.close()                                                # no way there
            return True
        self._knocks[s] = (address, port, started)
        self._sel.register(s, selectors.EVENT_WRITE, "knock")
        return True

    def call_out(self) -> None:
        """Ask every device on this computer's networks to say what it is, over mDNS and UPnP."""
        if not self._mdns:
            for net in self.networks:
                for what, into in (("mdns", self._mdns), ("upnp", self._upnp)):
                    s = self._udp_socket(net.address, what)
                    if s is not None:
                        into.append(s)
        for at in range(0, len(_ASKED), 4):
            self.ask_mdns([f"{name}.local" for name in _ASKED[at:at + 4]])
        for s in self._upnp:
            self._send(s, _UPNP_ASK, ("239.255.255.250", 1900))

    def ask_mdns(self, names: Sequence[str]) -> None:
        """Ask who has these mDNS names (their PTR records)."""
        for s in self._mdns:
            self._send(s, _mdns_ask(names), ("224.0.0.251", 5353))

    def listen(self, wait: float) -> list[Heard]:
        """What's been answered, waiting up to ``wait`` seconds for something."""
        out: list[Heard] = []
        for key, _events in self._sel.select(max(0.0, wait)):
            s: Any = key.fileobj
            if key.data == "knock":
                out += self._knocked(s)
                continue
            for _ in range(64):
                try:
                    data, addr = s.recvfrom(65536)
                except ConnectionError:                              # Windows: an earlier one went nowhere
                    continue
                except OSError:
                    break
                try:
                    out += self._read(key.data, data, addr[0])
                except (HearthglyphException, struct.error, ValueError, IndexError):     # not what it should be
                    pass
        late = time.perf_counter() - self.timeout
        for s in [s for s, (_a, _p, started) in self._knocks.items() if started < late]:
            self._forget(s)
        return out

    def _forget(self, s: socket.socket) -> tuple[str, int, float]:
        self._sel.unregister(s)
        s.close()
        return self._knocks.pop(s)

    def _knocked(self, s: socket.socket) -> list[Heard]:
        got = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        address, port, started = self._forget(s)
        if got not in (0, errno.ECONNREFUSED, getattr(errno, "WSAECONNREFUSED", 0)):
            return []
        return [Heard(address, "port", (time.perf_counter() - started) * 1000, port=port if got == 0 else 0)]

    def _read(self, what: str, data: bytes, sender: str) -> list[Heard]:
        if what == "ping":
            sent = self._pinged.get(sender)
            return [Heard(sender, "ping", (time.perf_counter() - sent) * 1000)] if sent and _is_pong(data, self._token) else []
        if what == "windows":
            got = netbios_names(data)
            if got is None:
                return []
            name, mac, files = got
            return [Heard(sender, "windows", mac=mac, names={name} - {""}, kinds={"shared files"} if files else set())]
        if what == "mdns":
            return _mdns_answer(data, sender)
        said = upnp_answer(data)
        if said is None:
            return []
        return [Heard(sender, "upnp", kinds={said["kind"]} - {""}, software=said["server"], location=said["location"])]

    def neighbours(self) -> dict[str, str] | None:
        """The system's neighbour table (:func:`neighbours`)."""
        return neighbours()

    def name_of(self, address: str) -> str:
        """What the network's own DNS calls an address, or nothing."""
        if not self._resolver:
            return ""
        got = query(address, "PTR", self._resolver, timeout=self.timeout).records("PTR")
        return _short(str(got[0].data).rstrip(".")) if got else ""

    def describe(self, address: str, location: str) -> tuple[str, str]:
        """A UPnP device's name and model, from the description it offers at ``location``."""
        return _description(address, location, self.timeout)

    def close(self) -> None:
        """Let go of every socket."""
        for s in list(self._knocks):
            self._forget(s)
        for s in (self._ping, self._udp, *self._mdns, *self._upnp):
            if s is not None:
                s.close()
        self._sel.close()


# --------------------------------------------------------------- the scanner
_Asks = Iterable[Callable[[], Any]]


class Scanner:
    """Finds devices. :meth:`run` does it and gives the :class:`Scan`; :meth:`start` does it in the background,
    where :meth:`so_far` is what's found, ``doing`` says what it's at, and ``progress`` is 0 to 1.

    :param addresses: what to scan (from :func:`parse_targets`)
    :param pace: how many questions a second, up to :data:`MAX_PACE`
    :param timeout: how long to wait for the last answers of each round, in seconds
    :param wire: what to ask through (tests pass a pretend one)
    :param on_change: called from the scanner's thread when something is found or it moves on
    """

    def __init__(self, addresses: Sequence[str], pace: float = 100, timeout: float = 1.5, wire: Asker | None = None,
                 on_change: Callable[[], None] | None = None):
        if not addresses:
            raise HearthValueError("nothing to scan")
        if len(addresses) > MAX_ADDRESSES:
            raise HearthValueError(f"at most {MAX_ADDRESSES:,} addresses at once")
        if not 0 < pace <= MAX_PACE:
            raise HearthValueError(f"the pace is up to {MAX_PACE:,} questions a second, and more than 0")
        if timeout <= 0:
            raise HearthValueError("the timeout must be more than 0")
        self.addresses = list(addresses)
        self.pace, self.timeout = pace, timeout
        self.on_change = on_change
        self.scan = Scan(asked=len(self.addresses))
        self.doing = "getting ready"
        self.progress = 0.0
        self.error: BaseException | None = None
        self._wire = wire
        self._wanted = set(self.addresses)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._next = 0.0
        self._asked_mdns = {f"{name}.local" for name in _ASKED}
        self._to_ask: deque[str] = deque()                           # mDNS services someone mentioned
        self._locations: dict[str, str] = {}
        self._before: dict[str, str] = {}
        self._table: dict[str, str] | None = None
        self._settled = False                                        # who's there is decided: only names are wanted

    # --------------------------------------------------------------- outside
    def start(self) -> "Scanner":
        """Scan in the background."""
        def work() -> None:
            try:
                self.run()
            except Exception as e:                                   # noqa: BLE001 - for whoever's watching
                self.error = e
                self._changed()
        self._thread = threading.Thread(target=work, daemon=True, name="scan")
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop soon, keeping what's been found."""
        self._stop.set()

    @property
    def running(self) -> bool:
        """Whether it's scanning in the background now."""
        return self._thread is not None and self._thread.is_alive()

    def so_far(self) -> Scan:
        """A copy of what's been found, safe to read while it runs."""
        with self._lock:
            s = self.scan
            return replace(s, hosts={a: h._copy() for a, h in s.hosts.items()}, notes=list(s.notes))

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:                                        # noqa: BLE001 - a screen gone away
                pass

    # ----------------------------------------------------------------- the run
    def run(self) -> Scan:
        """Scan, and give what was found."""
        self.scan.started = time.time()
        start = time.monotonic()
        wire = self._wire if self._wire is not None else Wire(self.timeout)
        try:
            self._go(wire)
        finally:
            wire.close()
            with self._lock:
                self.scan.seconds = time.monotonic() - start
        self.doing, self.progress = "stopped" if self._stop.is_set() else "done", 1.0
        self._changed()
        return self.scan

    def _go(self, wire: Asker) -> None:
        self._table = wire.neighbours()
        self._before = dict(self._table or {})
        hosts = self.scan.hosts
        mine = {n.address: n for n in wire.networks}
        nets = [n.network for n in wire.networks] if self._table is not None else []
        others = [a for a in self.addresses if a not in mine]
        near = {a for a in others if any(ipaddress.IPv4Address(a) in n for n in nets)}
        name = _short(socket.gethostname().split(".")[0])
        with self._lock:
            for a in self.addresses:
                if a in mine:
                    hosts[a] = Host(a, mine[a].mac, here=True, named={"dns": name} if name else {})
        if near:
            wire.call_out()

        def first() -> _Asks:
            for a in others:
                if wire.can_ping:
                    yield lambda a=a: wire.ping(a)
                if a in near:
                    yield lambda a=a: wire.nudge(a)

        def again() -> _Asks:
            for a in others:
                if a not in hosts and (wire.can_ping or a in near):
                    yield lambda a=a: (wire.ping if wire.can_ping else wire.nudge)(a)

        def knocks() -> _Asks:
            for port in KNOCKS:
                for a in others:
                    if hosts[a].quiet if a in hosts else a not in near:
                        yield lambda a=a, port=port: wire.knock(a, port)
        n = len(others)
        if near or wire.can_ping:
            self._round(wire, "asking every address", first(), n * wire.can_ping + len(near), 0.0, 0.45)
            if near:
                wire.call_out()                                      # some answer the second time
            self._round(wire, "asking the quiet ones again", again(), n - len(hosts), 0.45, 0.7)
        doubtful = sum(1 for a in others if (hosts[a].quiet if a in hosts else a not in near))
        if doubtful:
            self._round(wire, "trying a few ports", knocks(), doubtful * len(KNOCKS), 0.7, 0.85)
        self._tidy(wire)
        self._names(wire)
        with self._lock:
            for net in wire.networks:
                if net.router in hosts:
                    hosts[net.router].router = True
            self.scan.finished = not self._stop.is_set()

    def _round(self, wire: Asker, doing: str, asks: _Asks, total: int, lo: float, hi: float) -> None:
        """Ask at the set pace, then wait for the last answers."""
        self.doing, self.progress = doing, lo
        self._changed()
        looked = time.monotonic()
        for n, ask in enumerate(asks, 1):
            while True:
                if self._stop.is_set():
                    return
                now = time.monotonic()
                if now - looked > 1.0:
                    looked = now
                    self._look(wire)
                if now < self._next:
                    self._hear(wire, self._next - now)
                elif ask() is False:                                 # too many connections waiting
                    self._hear(wire, 0.02)
                else:
                    break
            self._next = max(self._next + 1 / self.pace, time.monotonic() - 0.05)       # no big burst after a pause
            self.progress = lo + (hi - lo) * min(1.0, n / max(1, total)) * 0.9
            self._hear(wire, 0)
        self._wait(wire, self.timeout)
        self._look(wire)

    def _wait(self, wire: Asker, seconds: float, until: Callable[[], bool] | None = None) -> None:
        end = time.monotonic() + seconds
        while not self._stop.is_set() and time.monotonic() < end and not (until and until()):
            self._hear(wire, min(0.1, max(0.0, end - time.monotonic())))

    # --------------------------------------------------------------- listening
    def _hear(self, wire: Asker, wait: float) -> None:
        heard = [h for h in wire.listen(wait) if h.address in self._wanted]
        if not heard:
            return
        with self._lock:
            for x in heard:
                h = self.scan.hosts.setdefault(x.address, Host(x.address))
                h.how.add(x.how)
                h.quiet = False
                h.mac = h.mac or x.mac
                h.kinds |= x.kinds
                h.software = h.software or x.software
                if x.ms is not None:
                    h.ms = x.ms if h.ms is None else min(h.ms, x.ms)
                if x.port:
                    h.ports.add(x.port)
                names = {n for n in x.names if n} | ({h.named[x.how]} if x.how in h.named else set())
                if names:                                            # the fullest: "Ada's Mac" over "Adas-Mac"
                    h.named[x.how] = max(names, key=lambda n: (len(n), n))
                if x.location:
                    self._locations.setdefault(x.address, x.location)
                for service in sorted(x.services - self._asked_mdns):
                    if len(self._asked_mdns) < 64:
                        self._asked_mdns.add(service)
                        self._to_ask.append(service)
        self._changed()

    def _look(self, wire: Asker) -> None:
        """See who's in the neighbour table now."""
        if self._settled:
            return
        table = self._table = wire.neighbours()
        changed = False
        with self._lock:
            for address, mac in (table or {}).items():
                if address not in self._wanted:
                    continue
                known = self.scan.hosts.get(address)
                if known is not None and known.here:
                    continue
                h = known or self.scan.hosts.setdefault(address, Host(address))
                changed = changed or known is None or h.mac != mac
                h.mac = mac
                if self._before.get(address) == mac and not h.how - {"neighbour"}:
                    h.quiet = True                                   # it was there already: is it still?
                else:
                    h.how.add("neighbour")
        if changed:
            self._changed()

    def _tidy(self, wire: Asker) -> None:
        """Leave out what turned out not to be there."""
        self._settled = True
        with self._lock:
            hosts, notes = self.scan.hosts, self.scan.notes
            for a in [a for a, h in hosts.items() if h.quiet and self._table is not None and a not in self._table]:
                del hosts[a]                                         # the system has given up on it since
            owners: dict[str, list[str]] = {}
            for a, h in hosts.items():
                if h.mac:
                    owners.setdefault(h.mac, []).append(a)
            for mac, held in owners.items():
                silent = [a for a in held if not hosts[a].how - {"neighbour"} and not hosts[a].here]
                if len(held) > _SHARED and silent:
                    for a in silent:
                        del hosts[a]
                    notes.append(f"{mac} answers for {len(silent)} addresses where nothing else was heard, as some "
                                 "routers do, so they're left out")
            if self._stop.is_set():
                notes.append("stopped before the end: there may be more")
            elif not wire.can_ping:
                notes.append("no pings: this system keeps them for administrators, so devices beyond your own network "
                             "are easier to miss")

    def _names(self, wire: Asker) -> None:
        """Find out what they're called."""
        found = [a for a, h in self.scan.hosts.items() if not h.here]
        if self._stop.is_set() or not found:
            return

        def asks() -> _Asks:
            for a in found:
                yield lambda a=a: wire.ask_mdns([reverse_name(a).rstrip(".")])
            while self._to_ask:
                yield lambda name=self._to_ask.popleft(): wire.ask_mdns([name])
        pool = ThreadPoolExecutor(8, thread_name_prefix="scan names")
        try:
            jobs: list[tuple[str, str, Future]] = [(a, "dns", pool.submit(wire.name_of, a)) for a in found]
            jobs += [(a, "upnp", pool.submit(wire.describe, a, at)) for a, at in list(self._locations.items())]
            self._round(wire, "asking their names", asks(), len(found), 0.85, 0.95)
            self._wait(wire, 10.0, until=lambda: all(j.done() for _a, _k, j in jobs))
            with self._lock:
                for a, kind, job in jobs:
                    if not job.done() or job.exception() is not None or a not in self.scan.hosts:
                        continue
                    h = self.scan.hosts[a]
                    if kind == "dns" and job.result():
                        h.named["dns"] = job.result()
                    elif kind == "upnp":
                        name, h.model = job.result()
                        if name:
                            h.named["upnp"] = name
        finally:
            pool.shutdown(wait=False, cancel_futures=True)


def discover(target: "str | Sequence[str] | None" = None, pace: float = 100, timeout: float = 1.5,
             wire: Asker | None = None) -> Scan:
    """Find the devices on a network (this computer's own, unless you say): see :func:`parse_targets` for
    what ``target`` can be. Only scan what's yours, or that you have permission to.

    :raises HearthValueError: the target can't be read, or is too big
    :raises ScanError: no target was given and this computer is on no network
    """
    texts = [target] if isinstance(target, str) else list(target or [])
    if not texts:
        nets = local_networks() if wire is None else wire.networks
        if not nets:
            raise ScanError("this computer doesn't seem to be on a network", hint="say what to scan, like 192.168.1.0/24")
        texts = [nets[0].target]
    return Scanner(parse_targets(texts), pace, timeout, wire).run()
