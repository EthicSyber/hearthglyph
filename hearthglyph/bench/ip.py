"""IP addresses and networks, worked out: what an address is, what's in a network, how to cut it
up, which ranges cover a span, and which of your lists an address is on. No network access.

::

    q = parse("192.168.10.77/26")           # an address in a network (or "10.0.0.0/8", "10.1.2.3",
                                            # "10.0.0.1 255.255.255.0", "10.0.0.1-10.0.0.50", IPv6)
    describe_address(q.address)["kind"]     # 'private'
    describe_network(q.network)["usable"]   # 62
    split(ip_network("10.0.0.0/22"), prefix=24)
    summarize("10.0.0.5", "10.0.0.20")      # the CIDR blocks that cover exactly that span
    merge(["10.0.0.0/25", "10.0.0.128/25"]) # [10.0.0.0/24]
    on_lists("10.20.1.5", {"office": [...], "vpn": [...]})

What kind of address it is comes from the IANA special-purpose registries (:data:`SPECIAL`):
private, shared (carrier-grade NAT), loopback, link-local, documentation, benchmarking,
multicast and the rest. Everything else is ``public``.
"""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence, Union

from ..errors import HearthValueError, StorageError

__all__ = ["IpError", "Query", "SPECIAL", "parse", "kind_of", "describe_address", "describe_network", "split",
           "summarize", "merge", "on_lists", "load_lists", "find_addresses", "report", "analyse", "MAX_LIST"]

Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]

#: The most subnets :func:`split` lists (the count is always given).
MAX_LIST = 4096


class IpError(HearthValueError):
    """Something that isn't an address, a network or a range of addresses."""


#: Special-purpose ranges: (network, kind, what it means). The most specific match wins.
SPECIAL: list[tuple[Network, str, str]] = [(ipaddress.ip_network(n), k, d) for n, k, d in [
    ("0.0.0.0/8", "this network", "means 'this network'; never a real destination"),
    ("0.0.0.0/32", "unspecified", "means 'no address' or 'every address here', as in a server listening on all"),
    ("10.0.0.0/8", "private", "private (RFC 1918): only reachable inside a network"),
    ("100.64.0.0/10", "shared", "shared address space (RFC 6598): an internet provider's carrier-grade NAT"),
    ("127.0.0.0/8", "loopback", "loopback: this computer itself"),
    ("169.254.0.0/16", "link-local", "link-local: given to itself when nothing handed out an address; "
                                     "only reachable on the same network segment"),
    ("169.254.169.254/32", "link-local", "link-local; cloud providers serve instance metadata here"),
    ("172.16.0.0/12", "private", "private (RFC 1918): only reachable inside a network"),
    ("192.0.0.0/24", "protocol", "reserved for protocol assignments (IETF)"),
    ("192.0.2.0/24", "documentation", "documentation (TEST-NET-1): for examples, nothing real lives here"),
    ("192.88.99.0/24", "6to4 relay", "the old 6to4 relay anycast range (deprecated)"),
    ("192.168.0.0/16", "private", "private (RFC 1918): only reachable inside a network"),
    ("198.18.0.0/15", "benchmarking", "for benchmarking network devices (RFC 2544)"),
    ("198.51.100.0/24", "documentation", "documentation (TEST-NET-2): for examples, nothing real lives here"),
    ("203.0.113.0/24", "documentation", "documentation (TEST-NET-3): for examples, nothing real lives here"),
    ("224.0.0.0/4", "multicast", "multicast: one sender, many listeners"),
    ("224.0.0.0/24", "multicast", "multicast on the local network only (routers, mDNS at 224.0.0.251)"),
    ("240.0.0.0/4", "reserved", "reserved for future use; not routed"),
    ("255.255.255.255/32", "broadcast", "the limited broadcast address: everyone on this network segment"),
    ("::/128", "unspecified", "means 'no address' or 'every address here'"),
    ("::1/128", "loopback", "loopback: this computer itself"),
    ("::ffff:0:0/96", "IPv4-mapped", "an IPv4 address written as IPv6"),
    ("64:ff9b::/96", "NAT64", "NAT64: an IPv4 address reached from an IPv6-only network"),
    ("64:ff9b:1::/48", "NAT64", "local-use NAT64"),
    ("100::/64", "discard", "discard-only: traffic here is dropped on purpose"),
    ("2001::/32", "Teredo", "Teredo: IPv6 tunnelled over IPv4 and UDP"),
    ("2001:db8::/32", "documentation", "documentation: for examples, nothing real lives here"),
    ("2002::/16", "6to4", "6to4: an IPv4 address carried inside IPv6"),
    ("3fff::/20", "documentation", "documentation (RFC 9637): for examples, nothing real lives here"),
    ("fc00::/7", "private", "unique local (RFC 4193): IPv6's private addresses"),
    ("fe80::/10", "link-local", "link-local: only reachable on the same network segment"),
    ("ff00::/8", "multicast", "multicast: one sender, many listeners"),
]]


@dataclass
class Query:
    """What :func:`parse` made of some text. ``kind`` is ``address`` (one address, ``network`` None),
    ``network`` (a network, and ``address`` an address in it when one was given, like
    ``10.1.2.3/24``) or ``range`` (``start`` to ``end``). ``disguised`` says the address was
    written in a disguised form (one big number, hex, octal or shortened), as attackers do."""
    kind: str
    address: Address | None = None
    network: Network | None = None
    start: Address | None = None
    end: Address | None = None
    disguised: bool = False
    text: str = ""


# ----------------------------------------------------------------- parsing
def _address(text: str) -> tuple[Address, bool]:
    t = text.strip().strip("[]")
    if "%" in t:                                     # fe80::1%en0: the zone doesn't matter here
        t = t.split("%", 1)[0]
    try:
        return ipaddress.ip_address(t), False
    except ValueError:
        pass
    from .url import parse_ip
    got = parse_ip(t)
    if got is not None:
        return ipaddress.ip_address(got[0]), got[1]
    raise IpError(f"{text.strip()!r} isn't an IP address",
                  hint="like 192.168.1.10, 10.0.0.0/8, 10.0.0.1-10.0.0.50 or 2001:db8::1")


def _mask_prefix(mask: str, version: int) -> int:
    """A netmask (255.255.255.0) or a wildcard mask (0.0.0.255) as a prefix length."""
    if mask.isdigit():
        return int(mask)
    try:
        m = ipaddress.ip_address(mask)
    except ValueError:
        raise IpError(f"{mask!r} isn't a prefix length or a netmask", hint="like /24 or 255.255.255.0") from None
    if m.version != version:
        raise IpError(f"the mask {mask} is IPv{m.version}, the address IPv{version}")
    bits = m.max_prefixlen
    n = int(m)
    if n and (n >> (bits - 1)) == 0:                  # leading zero bit: a wildcard (Cisco) mask
        n = ~n & ((1 << bits) - 1)
    ones = bin(n).count("1")
    if n != ((1 << bits) - 1) ^ ((1 << (bits - ones)) - 1):
        raise IpError(f"{mask} isn't a valid mask: its ones must all come first", hint="like 255.255.240.0")
    return ones


def parse(text: str) -> Query:
    """Read an address, a network or a range of addresses.

    Accepts ``10.1.2.3``, ``10.0.0.0/8``, ``10.1.2.3/24`` (an address in its network),
    ``10.1.2.3/255.255.255.0`` or ``10.1.2.3 255.255.255.0``, a wildcard mask
    (``10.0.0.0 0.0.0.255``), ``10.0.0.1-10.0.0.50`` (or ``10.0.0.1 - 50``), IPv6 in any form,
    ``[::1]``, defanged addresses (``10[.]0[.]0[.]1``), and the disguised forms browsers accept
    (``3232235777``, ``0xC0A80101``, ``0300.0250.1.1``).

    :raises IpError: it's none of those
    """
    raw = text.strip()
    t = raw.replace("[.]", ".").replace("(.)", ".").replace("[:]", ":")
    if not t:
        raise IpError("nothing to look at", hint="type an address, a network or a range")
    m = re.fullmatch(r"(\S+?)\s*(?:-|–|\bto\b)\s*(\S+)", t)
    if m and "/" not in t:
        start, d1 = _address(m.group(1))
        end_text = m.group(2)
        if start.version == 4 and end_text.isdigit() and int(end_text) < 256:     # 10.0.0.1-50
            end_text = str(start).rsplit(".", 1)[0] + "." + end_text
        end, d2 = _address(end_text)
        if start.version != end.version:
            raise IpError("a range can't go from IPv4 to IPv6")
        if end < start:
            start, end = end, start
        return Query("range", start=start, end=end, disguised=d1 or d2, text=raw)
    parts = t.split("/") if "/" in t else t.split()
    if len(parts) == 1:
        addr, disguised = _address(parts[0])
        return Query("address", address=addr, disguised=disguised, text=raw)
    if len(parts) != 2:
        raise IpError(f"{raw!r} isn't an address, a network or a range",
                      hint="like 192.168.1.10, 10.0.0.0/8, 10.0.0.1 255.255.255.0 or 10.0.0.1-10.0.0.50")
    addr, disguised = _address(parts[0])
    prefix = _mask_prefix(parts[1].strip(), addr.version)
    if not 0 <= prefix <= addr.max_prefixlen:
        raise IpError(f"/{prefix} is too long: IPv{addr.version} prefixes go up to /{addr.max_prefixlen}")
    net = ipaddress.ip_network(f"{addr}/{prefix}", strict=False)
    if addr == net.network_address and prefix < addr.max_prefixlen:
        return Query("network", network=net, disguised=disguised, text=raw)
    return Query("network", address=addr, network=net, disguised=disguised, text=raw)


# ------------------------------------------------------------- describing
def kind_of(addr: Address | Network) -> tuple[str, str]:
    """What kind of address (or network) this is, and what that means: ``("private", "...")``.
    Anything not in :data:`SPECIAL` is ``("public", ...)``."""
    if isinstance(addr, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
        hits = [(n, k, d) for n, k, d in SPECIAL if n.version == addr.version and addr.subnet_of(n)]
    else:
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            k, d = kind_of(addr.ipv4_mapped)
            return k, f"an IPv4 address written as IPv6 ({addr.ipv4_mapped}: {d})"
        hits = [(n, k, d) for n, k, d in SPECIAL if n.version == addr.version and addr in n]
    if not hits:
        return "public", "public: reachable on the internet (if anything answers there)"
    n, k, d = max(hits, key=lambda h: h[0].prefixlen)
    return k, d


def _dotted_binary(addr: Address) -> str:
    if addr.version == 4:
        return ".".join(f"{b:08b}" for b in addr.packed)
    return ":".join(f"{int.from_bytes(addr.packed[i:i + 2], 'big'):016b}" for i in range(0, 16, 2))


def describe_address(addr: Address | str) -> dict[str, Any]:
    """Everything about one address: its kind, its other forms (number, hex, binary, the
    reverse-DNS name), and for IPv6 its full form and any IPv4 address inside it."""
    a = ipaddress.ip_address(addr) if isinstance(addr, str) else addr
    kind, note = kind_of(a)
    out: dict[str, Any] = {"address": str(a), "version": a.version, "kind": kind, "note": note,
                           "integer": int(a), "hex": "0x" + a.packed.hex(), "binary": _dotted_binary(a),
                           "reverse": a.reverse_pointer}
    if a.version == 6:
        out["full"] = a.exploded
        inside = None
        if a.ipv4_mapped is not None:
            inside = ("IPv4-mapped", a.ipv4_mapped)
        elif a.sixtofour is not None:
            inside = ("6to4", a.sixtofour)
        elif a.teredo is not None:
            inside = ("Teredo client", a.teredo[1])
        elif a in ipaddress.ip_network("64:ff9b::/96"):
            inside = ("NAT64", ipaddress.ip_address(int(a) & 0xFFFFFFFF))
        if inside:
            out["ipv4_inside"] = {"how": inside[0], "address": str(inside[1])}
    else:
        first = a.packed[0]
        out["class"] = "A" if first < 128 else "B" if first < 192 else "C" if first < 224 else \
            "D (multicast)" if first < 240 else "E (reserved)"
    return out


def _usable(net: Network) -> tuple[Address, Address, int]:
    """The first and last address hosts can use, and how many there are (/31 and /32, and IPv6,
    have no network or broadcast address taken out)."""
    size = net.num_addresses
    if net.version == 6 or net.prefixlen >= net.max_prefixlen - 1:
        return net.network_address, net.broadcast_address, size
    return net.network_address + 1, net.broadcast_address - 1, size - 2


def describe_network(net: Network | str, address: Address | str | None = None) -> dict[str, Any]:
    """Everything about a network: its mask (and wildcard), first and last addresses, how many
    hosts it holds, the networks either side of it, and where ``address`` (if given) sits in it."""
    n = ipaddress.ip_network(net, strict=False) if isinstance(net, str) else net
    first, last, usable = _usable(n)
    kind, note = kind_of(n)
    out: dict[str, Any] = {
        "network": str(n), "version": n.version, "prefix": n.prefixlen, "netmask": str(n.netmask),
        "wildcard": str(n.hostmask), "first": str(first), "last": str(last), "usable": usable,
        "addresses": n.num_addresses, "kind": kind, "note": note,
        "mask_bits": _dotted_binary(n.netmask),
    }
    if n.version == 4:
        out["broadcast"] = str(n.broadcast_address) if n.prefixlen < 31 else None
    if n.prefixlen > 0:
        out["parent"] = str(n.supernet())
    top = (1 << n.max_prefixlen) - 1
    size = n.num_addresses
    base = int(n.network_address)
    out["previous"] = str(ipaddress.ip_network((base - size, n.prefixlen))) if base - size >= 0 else None
    out["next"] = str(ipaddress.ip_network((base + size, n.prefixlen))) if base + size + size - 1 <= top else None
    if address is not None:
        a = ipaddress.ip_address(address) if isinstance(address, str) else address
        if a not in n:
            raise IpError(f"{a} isn't in {n}")
        out["address"] = str(a)
        out["position"] = int(a) - base
        if a == n.network_address and n.version == 4 and n.prefixlen < 31:
            out["role"] = "the network's own address (not a host)"
        elif n.version == 4 and n.prefixlen < 31 and a == n.broadcast_address:
            out["role"] = "the broadcast address (not a host)"
        else:
            out["role"] = f"host {int(a) - int(first) + 1} of {usable:,}"
    return out


# -------------------------------------------------------- cutting and joining
def split(net: Network | str, prefix: int | None = None, count: int | None = None) -> tuple[list[Network], int]:
    """Cut a network into equal subnets, of a ``prefix`` length or at least ``count`` of them.
    Returns the first :data:`MAX_LIST` subnets and how many there are in all.

    :raises IpError: the prefix is shorter than the network's, or longer than an address
    """
    n = ipaddress.ip_network(net, strict=False) if isinstance(net, str) else net
    if count is not None:
        if count < 1:
            raise IpError("split into at least 1 subnet")
        prefix = n.prefixlen + max(0, (count - 1).bit_length())
    if prefix is None:
        prefix = min(n.prefixlen + 1, n.max_prefixlen)
    if prefix < n.prefixlen:
        raise IpError(f"/{prefix} is bigger than {n} itself", hint=f"subnets of {n} are /{n.prefixlen} or longer")
    if prefix > n.max_prefixlen:
        raise IpError(f"/{prefix} is too long for IPv{n.version}")
    total = 1 << (prefix - n.prefixlen)
    out = []
    for sub in n.subnets(new_prefix=prefix):
        out.append(sub)
        if len(out) >= MAX_LIST:
            break
    return out, total


def summarize(start: Address | str, end: Address | str) -> list[Network]:
    """The fewest CIDR blocks that cover exactly ``start`` to ``end``."""
    a = ipaddress.ip_address(start) if isinstance(start, str) else start
    b = ipaddress.ip_address(end) if isinstance(end, str) else end
    if a.version != b.version:
        raise IpError("a range can't go from IPv4 to IPv6")
    if b < a:
        a, b = b, a
    return list(ipaddress.summarize_address_range(a, b))


def merge(items: Iterable[Network | Address | str]) -> list[Network]:
    """Addresses and networks joined into the fewest networks that cover the same addresses
    (IPv4 first, then IPv6).

    :raises IpError: one of them isn't an address or network
    """
    nets: dict[int, list[Network]] = {4: [], 6: []}
    for it in items:
        if isinstance(it, str):
            q = parse(it)
            got = [q.network] if q.network is not None else \
                [ipaddress.ip_network(q.address)] if q.address is not None else summarize(q.start, q.end)
        elif isinstance(it, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
            got = [ipaddress.ip_network(it)]
        else:
            got = [it]
        for n in got:
            nets[n.version].append(n)
    return list(ipaddress.collapse_addresses(nets[4])) + list(ipaddress.collapse_addresses(nets[6]))


# ------------------------------------------------------------------ lists
def on_lists(item: Address | Network | str, lists: dict[str, Sequence[Network]]) -> list[tuple[str, str]]:
    """Which of your ``lists`` an address (or network) is on: ``[(list name, the entry it falls
    in)]``. A network is on a list when it's wholly inside one of its entries."""
    if isinstance(item, str):
        q = parse(item)
        item = q.network if q.network is not None and q.address is None else q.address or q.network
    out = []
    for name, entries in lists.items():
        for e in entries:
            if e.version != item.version:
                continue
            inside = item.subnet_of(e) if isinstance(item, (ipaddress.IPv4Network, ipaddress.IPv6Network)) \
                else item in e
            if inside:
                out.append((name, str(e)))
                break
    return out


def _entries(lines: Iterable[str], where: str) -> list[Network]:
    out = []
    for i, line in enumerate(lines, 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            q = parse(line)
        except IpError as e:
            raise IpError(f"{where}, line {i}: {e.message}") from None
        if q.kind == "range":
            out += summarize(q.start, q.end)
        else:
            out.append(q.network if q.network is not None and q.address is None
                       else ipaddress.ip_network(q.address if q.network is None else q.network))
    return out


def load_lists(*paths: str | Path) -> dict[str, list[Network]]:
    """Lists of addresses and networks from files. A plain file (one address, network or range a
    line; ``#`` starts a comment) is one list, named after the file; a JSON file is an object of
    named lists: ``{"office": ["10.20.0.0/16"], "vpn": ["10.99.0.0/24"]}``.

    :raises StorageError: a file can't be read
    :raises IpError: an entry isn't an address, network or range
    """
    out: dict[str, list[Network]] = {}
    for p in paths:
        path = Path(p)
        try:
            text = path.read_text("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        if path.suffix.lower() == ".json":
            try:
                data = json.loads(text)
            except json.JSONDecodeError as e:
                raise IpError(f"{path.name} isn't valid JSON: {e.msg} (line {e.lineno})") from None
            if not isinstance(data, dict) or not all(isinstance(v, list) for v in data.values()):
                raise IpError(f'{path.name}: a JSON file of lists looks like {{"office": ["10.20.0.0/16"]}}')
            for name, entries in data.items():
                out[str(name)] = _entries((str(e) for e in entries), f"{path.name}, {name}")
        else:
            out[path.stem] = _entries(text.splitlines(), path.name)
    return out


def find_addresses(text: str) -> list[tuple[Address, int]]:
    """The IP addresses in some text (logs, emails, defanged reports), each with how many times
    it appears, most frequent first."""
    from collections import Counter
    t = text.replace("[.]", ".").replace("(.)", ".").replace("[:]", ":")
    seen: Counter = Counter()
    for m in re.finditer(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])", t):
        try:
            seen[ipaddress.ip_address(m.group())] += 1
        except ValueError:
            pass
    for m in re.finditer(r"(?<![\w:])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])", t):
        try:
            a = ipaddress.ip_address(m.group())
        except ValueError:
            continue
        seen[a] += 1
    return sorted(seen.items(), key=lambda kv: (-kv[1], kv[0].version, kv[0]))


# ----------------------------------------------------------------- reports
def analyse(text: str, lists: dict[str, Sequence[Network]] | None = None, prefix: int | None = None,
            count: int | None = None) -> dict[str, Any]:
    """All there is to say about one query, as plain data (what ``--format json`` prints)."""
    q = parse(text)
    out: dict[str, Any] = {"query": q.text, "kind": q.kind}
    if q.disguised:
        out["disguised"] = True
    if q.address is not None:
        out["address"] = describe_address(q.address)
    if q.network is not None:
        out["network"] = describe_network(q.network, q.address)
    if q.kind == "range":
        blocks = summarize(q.start, q.end)
        out["range"] = {"start": str(q.start), "end": str(q.end), "addresses": int(q.end) - int(q.start) + 1,
                        "blocks": [str(b) for b in blocks]}
    if prefix is not None or count is not None:
        if q.network is None:
            raise IpError("only a network can be split", hint="like 10.0.0.0/22")
        subs, total = split(q.network, prefix, count)
        out["subnets"] = {"total": total, "prefix": subs[0].prefixlen, "listed": [str(s) for s in subs]}
    if lists:
        item = q.address if q.address is not None else q.network
        if item is not None:
            out["lists"] = [{"list": n, "entry": e} for n, e in on_lists(item, lists)]
    return out


def report(found: dict[str, Any]) -> str:
    """:func:`analyse`'s answer as text for people."""
    lines: list[str] = []

    def row(label: str, value: Any) -> None:
        if value not in (None, ""):
            lines.append(f"  {label:<12}{value}")
    if found.get("disguised"):
        lines.append("Written in a disguised form, as attackers do to slip past filters.")
    a = found.get("address")
    if a:
        lines.append(f"{a['address']}  (IPv{a['version']}, {a['kind']})")
        row("what", a["note"])
        row("full", a.get("full"))
        row("number", a["integer"])
        row("hex", a["hex"])
        row("binary", a["binary"])
        row("reverse", a["reverse"])
        row("class", a.get("class"))
        if a.get("ipv4_inside"):
            row("inside", f"{a['ipv4_inside']['address']} ({a['ipv4_inside']['how']})")
    n = found.get("network")
    if n:
        if lines:
            lines.append("")
        lines.append(f"{n['network']}  ({n['addresses']:,} addresses, {n['kind']})")
        if not a:
            row("what", n["note"])
        row("netmask", n["netmask"])
        row("wildcard", n["wildcard"])
        row("hosts", f"{n['first']} to {n['last']} ({n['usable']:,})")
        row("broadcast", n.get("broadcast"))
        row("in it", f"{n['address']}: {n['role']}" if n.get("address") else None)
        row("before", n.get("previous"))
        row("after", n.get("next"))
        row("inside", n.get("parent"))
    r = found.get("range")
    if r:
        lines.append(f"{r['start']} to {r['end']}  ({r['addresses']:,} addresses)")
        lines.append(f"  covered by {len(r['blocks'])} block{'s' if len(r['blocks']) != 1 else ''}:")
        lines += [f"    {b}" for b in r["blocks"]]
    s = found.get("subnets")
    if s:
        lines.append("")
        more = f", the first {len(s['listed']):,} listed" if s["total"] > len(s["listed"]) else ""
        lines.append(f"{s['total']:,} subnets of /{s['prefix']}{more}:")
        lines += [f"  {x}" for x in s["listed"]]
    if "lists" in found:
        lines.append("")
        lines += ([f"On {h['list']} (in {h['entry']})" for h in found["lists"]] or ["On none of your lists."])
    return "\n".join(lines) + "\n"
