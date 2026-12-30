"""DNS from scratch: queries built and answers read byte by byte, sent over UDP (and TCP when an
answer doesn't fit), to your own resolvers or any server you name. No dependencies.

::

    ans = query("example.com", "MX")                # asks the system's resolver
    for rr in ans.answers:
        print(rr.name, rr.ttl, rr.type, rr.text)    # example.com. 300 MX 10 mail.example.com.
    ans.ms, ans.server, ans.rcode                   # how long it took, who answered, NOERROR
    compare("example.com", "A", ["1.1.1.1", "9.9.9.9"])

Record types read: A, AAAA, NS, CNAME, PTR, MX, TXT, SOA, SRV, CAA, DS, DNSKEY, SSHFP, TLSA, NAPTR,
HTTPS and SVCB (and any other, as raw bytes). :func:`encode_message` writes messages too, which
is what the tests' little DNS server answers with.
"""
from __future__ import annotations

import base64
import ipaddress
import os
import random
import socket
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..errors import HearthOSError, HearthValueError

__all__ = ["DnsError", "TYPES", "RCODES", "Record", "Message", "Answer", "build_query", "parse_message",
           "encode_message", "query", "lookup_all", "compare", "system_resolvers", "reverse_name", "to_ascii",
           "PUBLIC_RESOLVERS", "COMMON_TYPES", "agreement", "answer_text"]

#: Record types by name and number.
TYPES = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12, "HINFO": 13, "MX": 15, "TXT": 16, "AAAA": 28,
         "SRV": 33, "NAPTR": 35, "DS": 43, "SSHFP": 44, "RRSIG": 46, "NSEC": 47, "DNSKEY": 48, "TLSA": 52,
         "SVCB": 64, "HTTPS": 65, "SPF": 99, "ANY": 255, "CAA": 257, "OPT": 41}
_NAMES = {v: k for k, v in TYPES.items()}
#: What an answer's response code means.
RCODES = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED", 6: "YXDOMAIN",
          7: "YXRRSET", 8: "NXRRSET", 9: "NOTAUTH", 10: "NOTZONE"}
RCODE_MEANING = {"NOERROR": "fine", "FORMERR": "the server couldn't read the question",
                 "SERVFAIL": "the server failed to get an answer (often broken DNSSEC or an unreachable zone)",
                 "NXDOMAIN": "no such name", "NOTIMP": "the server doesn't do that", "REFUSED": "the server won't answer"}
#: The types :func:`lookup_all` asks for.
COMMON_TYPES = ("A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "CAA")
#: Well-known public resolvers, for comparing answers.
PUBLIC_RESOLVERS = {"1.1.1.1": "Cloudflare", "8.8.8.8": "Google", "9.9.9.9": "Quad9", "208.67.222.222": "OpenDNS"}

_SVC_KEYS = {0: "mandatory", 1: "alpn", 2: "no-default-alpn", 3: "port", 4: "ipv4hint", 5: "ech", 6: "ipv6hint"}
_DNSSEC_ALGS = {5: "RSASHA1", 7: "RSASHA1-NSEC3", 8: "RSASHA256", 10: "RSASHA512", 13: "ECDSAP256SHA256",
                14: "ECDSAP384SHA384", 15: "ED25519", 16: "ED448"}


class DnsError(HearthOSError):
    """A question couldn't be asked or answered (no server, timeout, a broken answer)."""


# ---------------------------------------------------------------- names
def to_ascii(name: str) -> str:
    """A name as DNS carries it: international names in punycode (``münchen.de`` →
    ``xn--mnchen-3ya.de``), ending in a dot."""
    name = name.strip()
    if not name or name == ".":
        return "."
    labels = []
    for label in name.rstrip(".").split("."):
        if not label:
            raise HearthValueError(f"{name!r} has an empty label (two dots in a row)")
        try:
            label.encode("ascii")
            labels.append(label)
        except UnicodeEncodeError:
            labels.append("xn--" + label.lower().encode("punycode").decode("ascii"))
        if len(labels[-1]) > 63:
            raise HearthValueError(f"{label[:20]}… is longer than 63 letters, too long for a DNS label")
    out = ".".join(labels) + "."
    if len(out) > 254:
        raise HearthValueError("that name is longer than 253 letters, too long for DNS")
    return out


def reverse_name(address: str) -> str:
    """The name to look up for an address's PTR record: ``1.2.3.4`` → ``4.3.2.1.in-addr.arpa.``"""
    return ipaddress.ip_address(address).reverse_pointer + "."


def _encode_name(name: str, out: bytearray, offsets: dict[str, int] | None = None) -> None:
    name = name.rstrip(".")
    while name:
        if offsets is not None:
            key = name.lower()
            if key in offsets:
                out += struct.pack("!H", 0xC000 | offsets[key])
                return
            if len(out) < 0x3FFF:
                offsets[key] = len(out)
        label, _, name = name.partition(".")
        b = label.encode("ascii")
        out.append(len(b))
        out += b
    out.append(0)


def _read_name(data: bytes, pos: int) -> tuple[str, int]:
    """A (possibly compressed) name at ``pos``: the name and where the next field starts."""
    labels: list[str] = []
    end = None
    jumps = 0
    while True:
        if pos >= len(data):
            raise DnsError("the answer is cut short inside a name")
        n = data[pos]
        if n & 0xC0 == 0xC0:
            if pos + 1 >= len(data):
                raise DnsError("the answer is cut short inside a name")
            if end is None:
                end = pos + 2
            pos = ((n & 0x3F) << 8) | data[pos + 1]
            jumps += 1
            if jumps > 64:
                raise DnsError("the answer's names point round in a loop")
            continue
        if n & 0xC0:
            raise DnsError("the answer has a label of an unknown kind")
        pos += 1
        if n == 0:
            break
        labels.append(data[pos:pos + n].decode("ascii", "backslashreplace"))
        pos += n
    return ".".join(labels) + ".", (end if end is not None else pos)


# --------------------------------------------------------------- records
@dataclass
class Record:
    """One resource record. ``data`` is what it says (a dict, or an address or name for the
    simple types); :attr:`text` writes it the way zone files and ``dig`` do."""
    name: str
    type: str
    ttl: int
    data: Any
    cls: int = 1
    raw: bytes = b""

    @property
    def text(self) -> str:
        return _text(self.type, self.data)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "type": self.type, "ttl": self.ttl, "data": self.data, "text": self.text}


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _text(t: str, d: Any) -> str:
    if isinstance(d, str):
        return d
    if t == "MX":
        return f"{d['preference']} {d['exchange']}"
    if t in ("TXT", "SPF"):
        return " ".join(_quote(s) for s in d["strings"])
    if t == "SOA":
        return (f"{d['mname']} {d['rname']} {d['serial']} {d['refresh']} {d['retry']} {d['expire']} "
                f"{d['minimum']}")
    if t == "SRV":
        return f"{d['priority']} {d['weight']} {d['port']} {d['target']}"
    if t == "CAA":
        return f"{d['flags']} {d['tag']} {_quote(d['value'])}"
    if t == "DS":
        return f"{d['key_tag']} {d['algorithm']} {d['digest_type']} {d['digest']}"
    if t == "DNSKEY":
        return f"{d['flags']} {d['protocol']} {d['algorithm']} {d['key']}"
    if t == "SSHFP":
        return f"{d['algorithm']} {d['fp_type']} {d['fingerprint']}"
    if t == "TLSA":
        return f"{d['usage']} {d['selector']} {d['matching']} {d['data']}"
    if t == "NAPTR":
        return (f"{d['order']} {d['preference']} {_quote(d['flags'])} {_quote(d['service'])} "
                f"{_quote(d['regexp'])} {d['replacement']}")
    if t in ("HTTPS", "SVCB"):
        params = " ".join(f"{k}={v}" if v != "" else k for k, v in d["params"].items())
        return f"{d['priority']} {d['target']}" + (f" {params}" if params else "")
    if t == "HINFO":
        return f"{_quote(d['cpu'])} {_quote(d['os'])}"
    if isinstance(d, dict) and "hex" in d:
        return f"\\# {d['length']} {d['hex']}"
    return str(d)


def _strings(data: bytes) -> list[str]:
    out, i = [], 0
    while i < len(data):
        n = data[i]
        out.append(data[i + 1:i + 1 + n].decode("utf-8", "backslashreplace"))
        i += 1 + n
    return out


def _decode_rdata(t: str, msg: bytes, start: int, length: int) -> Any:
    rd = msg[start:start + length]
    try:
        if t == "A" and length == 4:
            return str(ipaddress.IPv4Address(rd))
        if t == "AAAA" and length == 16:
            return str(ipaddress.IPv6Address(rd))
        if t in ("NS", "CNAME", "PTR"):
            return _read_name(msg, start)[0]
        if t == "MX":
            return {"preference": struct.unpack("!H", rd[:2])[0], "exchange": _read_name(msg, start + 2)[0]}
        if t in ("TXT", "SPF"):
            return {"strings": _strings(rd)}
        if t == "SOA":
            mname, p = _read_name(msg, start)
            rname, p = _read_name(msg, p)
            serial, refresh, retry, expire, minimum = struct.unpack("!IIIII", msg[p:p + 20])
            return {"mname": mname, "rname": rname, "serial": serial, "refresh": refresh, "retry": retry,
                    "expire": expire, "minimum": minimum}
        if t == "SRV":
            prio, weight, port = struct.unpack("!HHH", rd[:6])
            return {"priority": prio, "weight": weight, "port": port, "target": _read_name(msg, start + 6)[0]}
        if t == "CAA":
            n = rd[1]
            return {"flags": rd[0], "tag": rd[2:2 + n].decode("ascii", "replace"),
                    "value": rd[2 + n:].decode("utf-8", "replace")}
        if t == "DS":
            tag, alg, dt = struct.unpack("!HBB", rd[:4])
            return {"key_tag": tag, "algorithm": alg, "digest_type": dt, "digest": rd[4:].hex().upper()}
        if t == "DNSKEY":
            flags, proto, alg = struct.unpack("!HBB", rd[:4])
            return {"flags": flags, "protocol": proto, "algorithm": alg,
                    "key": base64.b64encode(rd[4:]).decode("ascii")}
        if t == "SSHFP":
            return {"algorithm": rd[0], "fp_type": rd[1], "fingerprint": rd[2:].hex().upper()}
        if t == "TLSA":
            return {"usage": rd[0], "selector": rd[1], "matching": rd[2], "data": rd[3:].hex().upper()}
        if t == "HINFO":
            s = _strings(rd)
            return {"cpu": s[0] if s else "", "os": s[1] if len(s) > 1 else ""}
        if t == "NAPTR":
            order, pref = struct.unpack("!HH", rd[:4])
            i, parts = 4, []
            for _ in range(3):
                n = rd[i]
                parts.append(rd[i + 1:i + 1 + n].decode("utf-8", "replace"))
                i += 1 + n
            return {"order": order, "preference": pref, "flags": parts[0], "service": parts[1], "regexp": parts[2],
                    "replacement": _read_name(msg, start + i)[0]}
        if t in ("HTTPS", "SVCB"):
            prio = struct.unpack("!H", rd[:2])[0]
            target, p = _read_name(msg, start + 2)
            params: dict[str, str] = {}
            end = start + length
            while p + 4 <= end:
                key, n = struct.unpack("!HH", msg[p:p + 4])
                v = msg[p + 4:p + 4 + n]
                p += 4 + n
                name = _SVC_KEYS.get(key, f"key{key}")
                if key == 1:
                    params[name] = ",".join(_strings(v))
                elif key == 3:
                    params[name] = str(struct.unpack("!H", v)[0])
                elif key == 4:
                    params[name] = ",".join(str(ipaddress.IPv4Address(v[i:i + 4])) for i in range(0, len(v), 4))
                elif key == 6:
                    params[name] = ",".join(str(ipaddress.IPv6Address(v[i:i + 16])) for i in range(0, len(v), 16))
                elif key == 2:
                    params[name] = ""
                elif key == 0:
                    params[name] = ",".join(_SVC_KEYS.get(struct.unpack("!H", v[i:i + 2])[0], "?")
                                            for i in range(0, len(v), 2))
                else:
                    params[name] = base64.b64encode(v).decode("ascii")
            return {"priority": prio, "target": target, "params": params}
    except (struct.error, IndexError, ValueError) as e:
        raise DnsError(f"a {t} record in the answer is broken: {e}") from None
    return {"length": length, "hex": rd.hex().upper()}


def _encode_rdata(t: str, d: Any, out: bytearray, offsets: dict[str, int]) -> None:
    """Write a record's data (the reverse of reading it), at the end of ``out``."""
    if t == "A":
        out += ipaddress.IPv4Address(d).packed
    elif t == "AAAA":
        out += ipaddress.IPv6Address(d).packed
    elif t in ("NS", "CNAME", "PTR"):
        _encode_name(d, out, offsets)
    elif t == "MX":
        out += struct.pack("!H", d["preference"])
        _encode_name(d["exchange"], out, offsets)
    elif t in ("TXT", "SPF"):
        for s in d["strings"]:
            b = s.encode("utf-8")
            for i in range(0, max(1, len(b)), 255):
                part = b[i:i + 255]
                out.append(len(part))
                out += part
    elif t == "SOA":
        _encode_name(d["mname"], out, offsets)
        _encode_name(d["rname"], out, offsets)
        out += struct.pack("!IIIII", d["serial"], d["refresh"], d["retry"], d["expire"], d["minimum"])
    elif t == "SRV":
        out += struct.pack("!HHH", d["priority"], d["weight"], d["port"])
        _encode_name(d["target"], out, None)
    elif t == "CAA":
        tag = d["tag"].encode("ascii")
        out += bytes([d["flags"], len(tag)]) + tag + d["value"].encode("utf-8")
    elif t == "DS":
        out += struct.pack("!HBB", d["key_tag"], d["algorithm"], d["digest_type"]) + bytes.fromhex(d["digest"])
    elif t == "DNSKEY":
        out += struct.pack("!HBB", d["flags"], d["protocol"], d["algorithm"]) + base64.b64decode(d["key"])
    elif isinstance(d, dict) and "hex" in d:
        out += bytes.fromhex(d["hex"])
    else:
        raise HearthValueError(f"can't write {t} records yet")


# --------------------------------------------------------------- messages
@dataclass
class Message:
    """A whole DNS message: its header flags, the question, and the three sections."""
    id: int = 0
    qr: bool = False
    opcode: int = 0
    aa: bool = False
    tc: bool = False
    rd: bool = True
    ra: bool = False
    ad: bool = False
    cd: bool = False
    rcode: int = 0
    questions: list[tuple[str, str]] = field(default_factory=list)
    answers: list[Record] = field(default_factory=list)
    authority: list[Record] = field(default_factory=list)
    additional: list[Record] = field(default_factory=list)
    edns: dict[str, Any] | None = None

    @property
    def rcode_name(self) -> str:
        return RCODES.get(self.rcode, f"RCODE{self.rcode}")

    def flags(self) -> list[str]:
        return [n for n, on in (("qr", self.qr), ("aa", self.aa), ("tc", self.tc), ("rd", self.rd),
                                ("ra", self.ra), ("ad", self.ad), ("cd", self.cd)) if on]


def build_query(name: str, rtype: str = "A", qid: int | None = None, recurse: bool = True,
                edns: int = 1232, dnssec: bool = False) -> bytes:
    """A query for ``name``'s ``rtype`` records, ready to send (with EDNS, so big answers fit
    in ``edns`` bytes; ``dnssec`` asks for signatures too)."""
    t = rtype.upper()
    if t not in TYPES and not t.startswith("TYPE"):
        raise HearthValueError(f"unknown record type {rtype!r}", hint="like A, AAAA, MX, TXT, NS, CNAME, SOA or CAA")
    code = TYPES[t] if t in TYPES else int(t[4:])
    qid = random.SystemRandom().randrange(65536) if qid is None else qid
    out = bytearray(struct.pack("!HHHHHH", qid, 0x0100 if recurse else 0, 1, 0, 0, 1 if edns else 0))
    _encode_name(to_ascii(name), out)
    out += struct.pack("!HH", code, 1)
    if edns:
        out += b"\x00" + struct.pack("!HHIH", 41, edns, 0x8000 if dnssec else 0, 0)
    return bytes(out)


def _read_records(data: bytes, pos: int, count: int) -> tuple[list[Record], int, dict | None]:
    out, edns = [], None
    for _ in range(count):
        name, pos = _read_name(data, pos)
        if pos + 10 > len(data):
            raise DnsError("the answer is cut short inside a record")
        code, cls, ttl, length = struct.unpack("!HHIH", data[pos:pos + 10])
        pos += 10
        if pos + length > len(data):
            raise DnsError("the answer is cut short inside a record's data")
        t = _NAMES.get(code, f"TYPE{code}")
        if code == 41:
            edns = {"payload": cls, "version": (ttl >> 16) & 0xFF, "do": bool(ttl & 0x8000)}
        else:
            out.append(Record(name, t, ttl, _decode_rdata(t, data, pos, length), cls, data[pos:pos + length]))
        pos += length
    return out, pos, edns


def parse_message(data: bytes) -> Message:
    """Read a DNS message.

    :raises DnsError: it's too short or broken
    """
    if len(data) < 12:
        raise DnsError("the answer is too short to be DNS")
    qid, flags, qd, an, ns, ar = struct.unpack("!HHHHHH", data[:12])
    m = Message(qid, bool(flags & 0x8000), (flags >> 11) & 0xF, bool(flags & 0x400), bool(flags & 0x200),
                bool(flags & 0x100), bool(flags & 0x80), bool(flags & 0x20), bool(flags & 0x10), flags & 0xF)
    pos = 12
    for _ in range(qd):
        name, pos = _read_name(data, pos)
        code, _cls = struct.unpack("!HH", data[pos:pos + 4])
        m.questions.append((name, _NAMES.get(code, f"TYPE{code}")))
        pos += 4
    m.answers, pos, _ = _read_records(data, pos, an)
    m.authority, pos, _ = _read_records(data, pos, ns)
    m.additional, pos, m.edns = _read_records(data, pos, ar)
    return m


def _code(t: str) -> int:
    if t in TYPES:
        return TYPES[t]
    if t.startswith("TYPE") and t[4:].isdigit():
        return int(t[4:])
    raise HearthValueError(f"unknown record type {t!r}")


def encode_message(m: Message) -> bytes:
    """Write a DNS message (answers included): the other half of :func:`parse_message`."""
    flags = ((0x8000 if m.qr else 0) | (m.opcode << 11) | (0x400 if m.aa else 0) | (0x200 if m.tc else 0)
             | (0x100 if m.rd else 0) | (0x80 if m.ra else 0) | (0x20 if m.ad else 0) | (0x10 if m.cd else 0)
             | (m.rcode & 0xF))
    out = bytearray(struct.pack("!HHHHHH", m.id, flags, len(m.questions), len(m.answers), len(m.authority),
                                len(m.additional) + (1 if m.edns else 0)))
    offsets: dict[str, int] = {}
    for name, t in m.questions:
        _encode_name(to_ascii(name), out, offsets)
        out += struct.pack("!HH", _code(t), 1)
    for rr in m.answers + m.authority + m.additional:
        _encode_name(to_ascii(rr.name), out, offsets)
        out += struct.pack("!HHI", _code(rr.type), rr.cls, rr.ttl)
        at = len(out)
        out += b"\x00\x00"
        _encode_rdata(rr.type, rr.data, out, offsets)
        struct.pack_into("!H", out, at, len(out) - at - 2)
    if m.edns:
        out += b"\x00" + struct.pack("!HHIH", 41, m.edns.get("payload", 1232), 0x8000 if m.edns.get("do") else 0, 0)
    return bytes(out)


# -------------------------------------------------------------- asking
def system_resolvers() -> list[str]:
    """The resolvers this computer uses (from ``/etc/resolv.conf``; on Windows, from
    ``ipconfig /all``). Empty when they can't be found."""
    out: list[str] = []
    if sys.platform == "win32":
        try:
            import subprocess
            text = subprocess.run(["ipconfig", "/all"], capture_output=True, text=True, encoding="locale", errors="replace", timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        grab = False
        for line in text.splitlines():
            if "DNS Servers" in line:
                grab = True
                line = line.split(":", 1)[1]
            elif grab and not line.startswith(" " * 10):
                grab = False
            if grab:
                cand = line.strip().split("%")[0]
                try:
                    ipaddress.ip_address(cand)
                    out.append(cand)
                except ValueError:
                    pass
        return out
    try:
        text = Path(os.environ.get("HEARTHGLYPH_RESOLV_CONF", "/etc/resolv.conf")).read_text("utf-8", "replace")
    except OSError:
        return []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            cand = parts[1].split("%")[0]
            try:
                ipaddress.ip_address(cand)
            except ValueError:
                continue
            if cand not in out:
                out.append(cand)
    return out


@dataclass
class Answer:
    """What a server said to one question, and how it went: ``ms`` taken, over ``udp`` or ``tcp``."""
    name: str
    type: str
    server: str
    message: Message
    ms: float
    transport: str = "udp"
    size: int = 0

    @property
    def rcode(self) -> str:
        return self.message.rcode_name

    @property
    def answers(self) -> list[Record]:
        return self.message.answers

    def records(self, rtype: str | None = None) -> list[Record]:
        """The answers of a type (all of them by default; the CNAMEs on the way count for any)."""
        t = (rtype or self.type).upper()
        return [r for r in self.message.answers if t == "ANY" or r.type == t]

    def to_dict(self) -> dict[str, Any]:
        m = self.message
        return {"name": self.name, "type": self.type, "server": self.server, "rcode": self.rcode,
                "flags": m.flags(), "ms": round(self.ms, 1), "transport": self.transport, "size": self.size,
                "answers": [r.to_dict() for r in m.answers], "authority": [r.to_dict() for r in m.authority],
                "additional": [r.to_dict() for r in m.additional]}


def _server(server: str | None) -> tuple[str, int]:
    if not server:
        found = system_resolvers()
        if not found:
            raise DnsError("couldn't find this computer's DNS resolver", hint="name one, like --server 1.1.1.1")
        server = found[0]
    host, port = server, 53
    if server.startswith("["):                                # [2001:db8::53]:5353
        host, _, rest = server[1:].partition("]")
        port = int(rest[1:]) if rest.startswith(":") else 53
    elif server.count(":") == 1:
        host, p = server.split(":")
        port = int(p)
    return host, port


def _exchange_udp(q: bytes, host: str, port: int, timeout: float) -> bytes:
    fam = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(fam, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(q, (host, port))
        deadline = time.monotonic() + timeout
        while True:
            data, _addr = s.recvfrom(65535)
            if len(data) >= 2 and data[:2] == q[:2]:              # ignore anything that isn't our answer
                return data
            s.settimeout(max(0.01, deadline - time.monotonic()))


def _exchange_tcp(q: bytes, host: str, port: int, timeout: float) -> bytes:
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(struct.pack("!H", len(q)) + q)

        def read(n: int) -> bytes:
            buf = b""
            while len(buf) < n:
                chunk = s.recv(n - len(buf))
                if not chunk:
                    raise DnsError("the server closed the connection before answering in full")
                buf += chunk
            return buf
        (n,) = struct.unpack("!H", read(2))
        return read(n)


def query(name: str, rtype: str = "A", server: str | None = None, timeout: float = 3.0, tcp: bool = False,
          recurse: bool = True, dnssec: bool = False) -> Answer:
    """Ask ``server`` (this computer's resolver by default; ``host`` or ``host:port``) for
    ``name``'s ``rtype`` records. An answer cut short over UDP is asked again over TCP. An
    address as the name asks for its PTR record.

    :raises DnsError: no answer in time, or an answer that can't be read
    """
    t = rtype.upper()
    try:
        ipaddress.ip_address(name.strip())
        name, t = reverse_name(name.strip()), "PTR" if t in ("A", "AAAA") else t
    except ValueError:
        pass
    host, port = _server(server)
    q = build_query(name, t, recurse=recurse, dnssec=dnssec)
    start = time.perf_counter()
    transport = "tcp" if tcp else "udp"
    try:
        data = (_exchange_tcp if tcp else _exchange_udp)(q, host, port, timeout)
        msg = parse_message(data)
        if msg.tc and not tcp:
            transport = "tcp"
            data = _exchange_tcp(q, host, port, timeout)
            msg = parse_message(data)
    except (socket.timeout, TimeoutError):
        raise DnsError(f"{host} didn't answer within {timeout:g}s", hint="try another --server, or --tcp") from None
    except ConnectionRefusedError:
        raise DnsError(f"{host} refused the connection: nothing is answering DNS on port {port}") from None
    except OSError as e:
        raise DnsError(f"couldn't reach {host}: {e.strerror or e}", cause=e) from e
    ms = (time.perf_counter() - start) * 1000
    if msg.id != struct.unpack("!H", q[:2])[0]:
        raise DnsError(f"{host} answered a different question")
    return Answer(to_ascii(name), t, f"{host}" + (f":{port}" if port != 53 else ""), msg, ms, transport, len(data))


def lookup_all(name: str, types: Sequence[str] = COMMON_TYPES, server: str | None = None,
               timeout: float = 3.0) -> dict[str, Answer | DnsError]:
    """Ask for each of ``types`` at once; each comes back as its :class:`Answer`, or the
    :class:`DnsError` that stopped it."""
    from concurrent.futures import ThreadPoolExecutor
    out: dict[str, Answer | DnsError] = {}

    def one(t: str) -> tuple[str, Answer | DnsError]:
        try:
            return t, query(name, t, server, timeout)
        except DnsError as e:
            return t, e
    with ThreadPoolExecutor(max_workers=min(8, len(types)) or 1) as pool:
        for t, got in pool.map(one, types):
            out[t] = got
    return out


def compare(name: str, rtype: str = "A", servers: Iterable[str] | None = None,
            timeout: float = 3.0) -> list[tuple[str, Answer | DnsError]]:
    """Ask several servers the same question (this computer's resolvers and the well-known public
    ones, by default), to see whether they agree and how fast they are."""
    from concurrent.futures import ThreadPoolExecutor
    servers = list(servers) if servers is not None else list(dict.fromkeys(system_resolvers() + list(PUBLIC_RESOLVERS)))

    def one(srv: str) -> tuple[str, Answer | DnsError]:
        try:
            return srv, query(name, rtype, srv, timeout)
        except DnsError as e:
            return srv, e
    with ThreadPoolExecutor(max_workers=min(8, len(servers)) or 1) as pool:
        return list(pool.map(one, servers))


def agreement(results: Sequence[tuple[str, Answer | DnsError]]) -> dict[str, list[str]]:
    """Which servers gave which answer: ``{answer text: [servers]}`` (errors by their message)."""
    out: dict[str, list[str]] = {}
    for srv, got in results:
        if isinstance(got, DnsError):
            key = "✖ " + got.message
        elif got.rcode != "NOERROR":
            key = got.rcode
        else:
            key = " | ".join(sorted(r.text for r in got.records())) or "(nothing)"
        out.setdefault(key, []).append(srv)
    return out


def answer_text(a: Answer, short: bool = False) -> str:
    """An answer written out the way ``dig`` does (``short``: just the records' data)."""
    m = a.message
    if short:
        return "".join(r.text + "\n" for r in m.answers)
    lines = [f";; {a.name} {a.type} from {a.server} over {a.transport.upper()}: {a.rcode} "
             f"({RCODE_MEANING.get(a.rcode, '')}) in {a.ms:.0f} ms, {a.size} bytes",
             f";; flags: {' '.join(m.flags())}" + ("  (DNSSEC checked)" if m.ad else "")]
    for title, recs in (("ANSWER", m.answers), ("AUTHORITY", m.authority), ("ADDITIONAL", m.additional)):
        if recs:
            lines.append("")
            lines.append(f";; {title}")
            width = max(len(r.name) for r in recs)
            lines += [f"{r.name:<{width}} {r.ttl:>7} {r.type:<6} {r.text}" for r in recs]
    return "\n".join(lines) + "\n"
