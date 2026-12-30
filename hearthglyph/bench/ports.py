"""Ports: what's listening on this computer (which program, and who can reach it), and a connect
check of the ports on a host you own.

::

    for p in listening():                      # this computer's open ports
        print(p.proto, p.address, p.port, p.service, p.reach, p.process)
    findings(listening())                      # databases open to every network, and the like
    results = check("192.168.1.10", parse_ports("common"))
    [r for r in results if r.state == "open"]

Listening ports come from ``/proc/net`` on Linux, ``lsof`` on macOS, and ``netstat`` on Windows.
Without administrator rights, some systems show only your own programs' names.

:func:`check` opens a TCP connection to each port and closes it, nothing more. Only check hosts
that are yours, or that you have permission to test: :func:`is_own_network` says whether a host
is this computer or on a private network, and the command line asks for ``--mine`` otherwise.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Sequence

from ..errors import HearthValueError

if TYPE_CHECKING:
    from .checks import Finding
    from .services import Service
    from .weaknesses import Report

__all__ = ["Listening", "PortResult", "listening", "parse_proc", "parse_lsof", "parse_netstat", "findings",
           "parse_ports", "check", "is_own_network", "service_name", "SERVICES", "COMMON", "RISKY", "MAX_PORTS"]

#: Well-known ports and what usually listens on them.
SERVICES = {20: "ftp-data", 21: "ftp", 22: "ssh", 23: "telnet", 25: "smtp", 53: "dns", 67: "dhcp", 68: "dhcp",
            69: "tftp", 80: "http", 88: "kerberos", 110: "pop3", 111: "rpcbind", 123: "ntp", 135: "msrpc",
            137: "netbios", 138: "netbios", 139: "netbios", 143: "imap", 161: "snmp", 389: "ldap", 443: "https",
            445: "smb", 465: "smtps", 514: "syslog", 515: "printer", 548: "afp", 554: "rtsp (cameras)", 587: "submission", 631: "ipp",
            636: "ldaps", 853: "dns-over-tls", 873: "rsync", 993: "imaps", 995: "pop3s", 1080: "socks",
            1194: "openvpn", 1433: "mssql", 1434: "mssql browser", 1521: "oracle", 1883: "mqtt", 2049: "nfs", 2375: "docker",
            2376: "docker-tls", 3000: "dev server", 3128: "proxy", 3306: "mysql", 3389: "rdp", 3478: "stun",
            4369: "erlang epmd", 5000: "dev server", 5060: "sip", 5173: "vite", 5353: "mdns", 5432: "postgres",
            5672: "amqp", 5683: "coap", 5900: "vnc", 5985: "winrm", 5986: "winrm-tls", 6379: "redis", 6443: "kubernetes",
            7000: "airplay", 7001: "afs", 8000: "dev server", 8008: "http-alt", 8009: "chromecast", 8080: "http-alt",
            8081: "http-alt", 8123: "home assistant", 8443: "https-alt", 8888: "jupyter", 9000: "dev server", 9090: "prometheus",
            9092: "kafka", 9100: "printer", 9200: "elasticsearch", 9300: "elasticsearch", 11211: "memcached",
            27017: "mongodb", 32400: "plex", 41641: "tailscale", 51820: "wireguard"}
#: The ports :func:`parse_ports` means by ``common``.
COMMON = (21, 22, 23, 25, 53, 80, 110, 111, 135, 139, 143, 389, 443, 445, 465, 548, 554, 587, 631, 993, 995, 1433, 1521,
          1883, 2049, 2375, 3000, 3306, 3389, 5000, 5432, 5900, 5985, 6379, 6443, 8000, 8009, 8080, 8123, 8443, 8888, 9000,
          9090, 9100, 9200, 11211, 27017, 32400)
#: Services that shouldn't be reachable from every network: they usually trust whoever connects.
RISKY = {23: "telnet sends everything, passwords too, unencrypted", 2375: "an unprotected Docker API gives "
         "control of this computer", 3306: "a database", 5432: "a database", 6379: "Redis trusts whoever "
         "connects", 9200: "Elasticsearch has no login by default", 11211: "memcached has no login",
         27017: "a database", 1433: "a database", 5900: "remote desktop (VNC)", 3389: "remote desktop",
         445: "file sharing", 139: "file sharing", 8888: "Jupyter runs code for whoever connects",
         2049: "file sharing (NFS)", 1883: "MQTT often has no login", 5985: "remote management"}
MAX_PORTS = 1024


def service_name(port: int, proto: str = "tcp") -> str:
    """What usually listens on a port (empty if nothing well known)."""
    if port == 443 and proto.startswith("udp"):
        return "http/3"
    if port in SERVICES:
        return SERVICES[port]
    try:
        return socket.getservbyport(port, "udp" if proto.startswith("udp") else "tcp")
    except (OSError, OverflowError):
        return ""


# ------------------------------------------------------------- listening
@dataclass
class Listening:
    """A port open on this computer: ``proto`` (``tcp``/``udp``, with ``6`` for IPv6), the
    ``address`` it's bound to, the program (when the system says), and who can reach it."""
    proto: str
    address: str
    port: int
    pid: int | None = None
    process: str = ""

    @property
    def service(self) -> str:
        return service_name(self.port, self.proto)

    @property
    def reach(self) -> str:
        """Who can reach it: ``every network``, ``this computer only`` or ``one address``."""
        a = self.address.strip("[]")
        if a in ("0.0.0.0", "::", "*", ""):
            return "every network"
        try:
            ip = ipaddress.ip_address(a.split("%")[0])
        except ValueError:
            return "one address"
        return "this computer only" if ip.is_loopback else "one address"

    def to_dict(self) -> dict:
        return {"proto": self.proto, "address": self.address, "port": self.port, "service": self.service,
                "reach": self.reach, "pid": self.pid, "process": self.process}


def _proc_addr(hexaddr: str) -> tuple[str, int]:
    host, port = hexaddr.split(":")
    raw = bytes.fromhex(host)
    if len(raw) == 4:
        addr = str(ipaddress.IPv4Address(raw[::-1]))
    else:                                           # four little-endian 32-bit words
        addr = str(ipaddress.IPv6Address(b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4))))
    return addr, int(port, 16)


def parse_proc(tables: dict[str, str], owners: dict[int, tuple[int, str]] | None = None) -> list[Listening]:
    """Read Linux's ``/proc/net/{tcp,tcp6,udp,udp6}`` (given as ``{name: text}``). ``owners`` maps
    socket inodes to ``(pid, program)``."""
    out = []
    for name, text in tables.items():
        for line in text.splitlines()[1:]:
            f = line.split()
            if len(f) < 10:
                continue
            state = f[3]
            if name.startswith("tcp") and state != "0A":            # 0A: LISTEN
                continue
            if name.startswith("udp") and f[2].split(":")[1] != "0000":
                continue                                            # connected UDP sockets aren't listening
            addr, port = _proc_addr(f[1])
            inode = int(f[9]) if f[9].isdigit() else 0
            pid, prog = (owners or {}).get(inode, (None, ""))
            out.append(Listening(name, addr, port, pid, prog))
    return out


def _proc_owners() -> dict[int, tuple[int, str]]:
    owners: dict[int, tuple[int, str]] = {}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            fds = list((d / "fd").iterdir())
        except OSError:
            continue
        prog = ""
        for fd in fds:
            try:
                link = os.readlink(fd)
            except OSError:
                continue
            m = re.match(r"socket:\[(\d+)\]", link)
            if m:
                if not prog:
                    try:
                        prog = (d / "comm").read_text("utf-8", "replace").strip()
                    except OSError:
                        prog = "?"
                owners[int(m.group(1))] = (int(d.name), prog)
    return owners


def parse_lsof(text: str, proto_hint: str = "") -> list[Listening]:
    """Read ``lsof -nP -F pcPtn`` output (macOS and others)."""
    out, pid, cmd, proto, ftype = [], None, "", proto_hint, ""
    for line in text.splitlines():
        if not line:
            continue
        tag, val = line[0], line[1:]
        if tag == "p":
            pid = int(val) if val.isdigit() else None
        elif tag == "c":
            cmd = val
        elif tag == "P":
            proto = val.lower()
        elif tag == "t":
            ftype = val
        elif tag == "n":
            if "->" in val:                                         # a connection, not a listener
                continue
            host, _, port = val.rpartition(":")
            if not port.isdigit():
                continue
            host = host.strip("[]")
            v6 = ftype == "IPv6" or ":" in host
            wild = "::" if v6 else "0.0.0.0"
            out.append(Listening(proto + ("6" if v6 else ""), wild if host == "*" else host, int(port), pid, cmd))
    seen, unique = set(), []
    for item in out:
        key = (item.proto, item.address, item.port, item.pid)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def parse_netstat(text: str, names: dict[int, str] | None = None) -> list[Listening]:
    """Read Windows' ``netstat -ano`` output (``names``: process names by PID)."""
    out = []
    for line in text.splitlines():
        f = line.split()
        if len(f) < 4 or f[0].upper() not in ("TCP", "UDP"):
            continue
        proto = f[0].lower()
        if proto == "tcp" and (len(f) < 5 or f[3].upper() != "LISTENING"):
            continue
        host, _, port = f[1].rpartition(":")
        if not port.isdigit():
            continue
        host = host.strip("[]")
        pid = int(f[-1]) if f[-1].isdigit() else None
        out.append(Listening(proto + ("6" if ":" in host else ""), host, int(port), pid,
                             (names or {}).get(pid or -1, "")))
    return out


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="locale", errors="replace", timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def listening() -> list[Listening]:
    """This computer's listening ports, sorted by port. Empty if the system won't say."""
    found: list[Listening] = []
    if sys.platform.startswith("linux") and Path("/proc/net/tcp").exists():
        tables = {}
        for name in ("tcp", "tcp6", "udp", "udp6"):
            try:
                tables[name] = Path(f"/proc/net/{name}").read_text("utf-8")
            except OSError:
                pass
        found = parse_proc(tables, _proc_owners())
    elif sys.platform == "win32":
        names = {}
        for line in _run(["tasklist", "/fo", "csv", "/nh"]).splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) > 1 and parts[1].isdigit():
                names[int(parts[1])] = parts[0].strip('"')
        found = parse_netstat(_run(["netstat", "-ano"]), names)
    else:
        found = parse_lsof(_run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-FpcPtn"]), "tcp")
        found += parse_lsof(_run(["lsof", "-nP", "-iUDP", "-FpcPtn"]), "udp")
    return sorted(found, key=lambda p: (p.port, p.proto, p.address))


def findings(ports: Sequence[Listening]) -> list[tuple[str, str]]:
    """What's worth knowing about this computer's open ports: ``(level, text)``, ``warn`` for
    services open to every network that shouldn't be."""
    out = []
    for p in ports:
        if p.reach != "every network":
            continue
        why = RISKY.get(p.port)
        if why and p.proto.startswith("tcp"):
            who = f" ({p.process})" if p.process else ""
            out.append(("warn", f"port {p.port}{who} is open to every network: {why}. If only this computer "
                                f"uses it, bind it to 127.0.0.1"))
    open_all = sum(1 for p in ports if p.reach == "every network")
    if ports:
        out.append(("info", f"{len(ports)} ports open, {open_all} of them to every network "
                            "(a firewall may still block them)"))
    return out


# ---------------------------------------------------------------- checking
def parse_ports(text: str, most: int = MAX_PORTS) -> list[int]:
    """Ports from ``22,80,443``, ``8000-8010`` and ``common``, mixed as you like, in order.

    :raises HearthValueError: something isn't a port, or there are more than ``most``
    """
    out: list[int] = []
    for part in re.split(r"[,\s]+", text.strip()):
        if not part:
            continue
        if part.lower() == "common":
            out += COMMON
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise HearthValueError(f"{part!r} isn't a port or a range", hint="like 22,80,443 or 8000-8100 or common")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if not (1 <= a <= 65535 and 1 <= b <= 65535) or b < a:
            raise HearthValueError(f"{part}: ports go from 1 to 65535")
        if b - a + 1 > most:
            raise HearthValueError(f"{part} is {b - a + 1} ports: at most {most} at a time")
        out += range(a, b + 1)
    unique = list(dict.fromkeys(out))
    if len(unique) > most:
        raise HearthValueError(f"that's {len(unique)} ports: at most {most} at a time")
    if not unique:
        raise HearthValueError("no ports given", hint="like 22,80,443 or common")
    return unique


@dataclass
class PortResult:
    """What a port did when connected to: ``open`` (something answered), ``closed`` (refused) or
    ``filtered`` (no answer at all: a firewall drops it, or the host is down), and any greeting it sent. ``service``
    is what usually listens there; ``found`` is what really does, once :func:`~hearthglyph.bench.services.identify`
    has asked, and ``weak`` what's published about each program there, once a
    :class:`~hearthglyph.bench.weaknesses.WeaknessList` has checked, and ``checks`` what the
    :class:`~hearthglyph.bench.checks.Checker` saw there."""
    port: int
    state: str
    ms: float | None = None
    banner: str = ""
    error: str = ""
    proto: str = "tcp"
    found: Service | None = None
    weak: list[Report] | None = None
    checks: list[Finding] | None = None

    @property
    def service(self) -> str:
        return service_name(self.port, self.proto)

    def to_dict(self) -> dict:
        return {"port": self.port, "proto": self.proto, "state": self.state, "service": self.service, "ms": self.ms, "banner": self.banner,
                **({} if self.found is None else {"found": self.found.to_dict()}),
                **({} if self.weak is None else {"weaknesses": [w.to_dict() for w in self.weak]}),
                **({} if self.checks is None else {"checks": [f.to_dict() for f in self.checks]})}


def is_own_network(host: str) -> bool:
    """True if ``host`` is this computer or on a private network (what's yours to check without asking)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    for *_x, addr in infos:
        ip = ipaddress.ip_address(addr[0].split("%")[0])
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            return False
    return bool(infos)


def _probe(address: str, port: int, timeout: float, banner: bool) -> PortResult:
    start = time.perf_counter()
    fam = socket.AF_INET6 if ":" in address else socket.AF_INET
    with socket.socket(fam, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.connect((address, port))
        except ConnectionRefusedError:
            return PortResult(port, "closed", (time.perf_counter() - start) * 1000)
        except (socket.timeout, TimeoutError):
            return PortResult(port, "filtered")
        except OSError as e:
            return PortResult(port, "filtered", error=e.strerror or str(e))
        ms = (time.perf_counter() - start) * 1000
        text = ""
        if banner:
            s.settimeout(min(timeout, 0.6))
            try:
                data = s.recv(256)
                text = data.decode("utf-8", "replace").strip().splitlines()[0][:120] if data.strip() else ""
            except (OSError, IndexError):
                pass
        return PortResult(port, "open", ms, text)


def check(host: str, ports: Iterable[int], timeout: float = 1.0, workers: int = 64, banner: bool = True,
          progress: Callable[[int, int], None] | None = None) -> list[PortResult]:
    """Connect to each port of ``host`` (a TCP connect, then hang up; with ``banner``, read
    anything it says first). In port order. Only check hosts you own or may test.

    :raises HearthValueError: the host doesn't resolve, or there are too many ports
    """
    ports = list(ports)
    if len(ports) > MAX_PORTS:
        raise HearthValueError(f"at most {MAX_PORTS} ports at a time")
    try:
        address = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)[0][4][0]
    except (socket.gaierror, UnicodeError):
        raise HearthValueError(f"there's no such host as {host}") from None
    done = 0
    results: list[PortResult] = []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(ports)))) as pool:
        for r in pool.map(lambda p: _probe(address, p, timeout, banner), ports):
            results.append(r)
            done += 1
            if progress is not None:
                progress(done, len(ports))
    return results
