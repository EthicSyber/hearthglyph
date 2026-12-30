"""Lists of addresses for a firewall rule file to block, from a file or fetched when you ask.

In a rule file, a list gets a name like anything else::

    bad = list "drop.txt"

    block in from bad
    block out to bad

The file is next to the rule file. It has an address, a network or a range on each line, and what comes after it doesn't matter:
that's how most published lists are written, CSV and JSON lines (``{"cidr": "192.0.2.0/24"}``) included.

A list is made by somebody else, so it's never trusted with your own network. What's left out of every list: this computer's networks
and the servers it asks for names, private and link-local addresses, multicast, and any network so wide that it can't be meant.

::

    text = fetch_list("drop")                   # only when you ask
    bad = read_list(text, own_networks())
    len(bad.addresses), bad.left_out
"""
from __future__ import annotations

import datetime as _dt
import ipaddress
import json
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from .firewall import FirewallError

__all__ = ["read_list", "fetch_list", "own_networks", "AddressList", "KNOWN", "KnownList"]

_BIGGEST = 20_000_000                                                  # bytes
_MOST = 100_000                                                        # networks, once joined
_NEVER = {n: why for why, nets in (
    ("a private network", ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")), ("this computer", ("127.0.0.0/8", "::1/128", "0.0.0.0/8", "::/128")),
    ("an address on the same cable or Wi-Fi", ("169.254.0.0/16", "fe80::/10")), ("shared by a provider's customers", ("100.64.0.0/10",)),
    ("for many computers at once", ("224.0.0.0/4", "ff00::/8", "255.255.255.255/32"))) for n in map(ipaddress.ip_network, nets)}


@dataclass(frozen=True)
class KnownList:
    """A published list that can be fetched by name: what it ``is``, whose it is (``by``), and the ``urls`` it's in."""
    about: str
    by: str
    urls: tuple[str, ...]


#: Lists that :func:`fetch_list` knows by name. None comes with hearthglyph.
KNOWN = {"drop": KnownList("networks taken over or run by criminals (DROP: don't route or peer)", "The Spamhaus Project, https://www.spamhaus.org/drop/",
                           ("https://www.spamhaus.org/drop/drop_v4.json", "https://www.spamhaus.org/drop/drop_v6.json"))}


@dataclass
class AddressList:
    """What a list says to block: ``addresses`` in order and joined where they meet, what was ``left_out`` with why, how many lines
    weren't addresses (``skipped``), and the day it was ``fetched``, if it says."""
    addresses: tuple[str, ...] = ()
    left_out: list[tuple[str, str]] = field(default_factory=list)
    skipped: int = 0
    fetched: str = ""
    name: str = ""

    def age(self, today: "_dt.date | None" = None) -> int | None:
        """How many days ago it was fetched, or None if it doesn't say."""
        try:
            return ((today or _dt.date.today()) - _dt.date.fromisoformat(self.fetched)).days
        except ValueError:
            return None

    @property
    def text(self) -> str:
        """In a line."""
        out = f"{len(self.addresses):,} network{'s' * (len(self.addresses) != 1)} from {self.name or 'the list'}" + (f", fetched {self.fetched}" if self.fetched else "")
        if self.left_out:
            some = "; ".join(f"{a}, {why}" for a, why in self.left_out[:3]) + (f"; and {len(self.left_out) - 3:,} more" if len(self.left_out) > 3 else "")
            out += f". Left out, since it isn't safe to block: {some}"
        return out


def own_networks() -> list[Any]:
    """This computer's networks, and the servers it asks for names: what no list should be able to block."""
    from .dns import system_resolvers
    from .scan import local_networks
    out: list[Any] = [n.network for n in local_networks()]
    for x in system_resolvers():
        try:
            out.append(ipaddress.ip_network(x.partition("%")[0].strip("[]")))
        except ValueError:
            continue
    return out


def _networks(word: str) -> list[Any]:
    """The networks a word stands for, or nothing if it isn't an address."""
    first, dash, last = word.partition("-")
    try:
        if dash:
            return list(ipaddress.summarize_address_range(ipaddress.ip_address(first), ipaddress.ip_address(last)))
        return [ipaddress.ip_network(word, strict=False)]
    except (ValueError, TypeError):
        return []


def _words(line: str) -> list[str]:
    """What could be the address in a line."""
    if line.startswith("{"):
        try:
            got = json.loads(line)
        except (ValueError, RecursionError):
            return [line]
        if "cidr" not in got and "ip" not in got and "type" in got:
            return []                                                  # about the list itself
        return [str(got.get("cidr") or got.get("ip") or got.get("ip_address") or "?")]
    return [x for x in re.split(r"[\s,;\t]+", line.replace(" - ", "-").replace('"', "")) if x][:4]


def read_list(text: str, own: Sequence[Any] = (), name: str = "") -> AddressList:
    """Read a list of addresses.

    :param own: networks that must never be blocked, besides those that never are (:func:`own_networks`)

    :raises FirewallError: it isn't a list of addresses, or it's far too long
    """
    out = AddressList(name=name)
    m = re.search(r"^# fetched (\d{4}-\d\d-\d\d) ", text[:2000], re.M)
    out.fetched = m[1] if m else ""
    never = [*((n, "this computer's own network, or a server it uses") for n in own), *_NEVER.items()]
    good: dict[int, set[Any]] = {4: set(), 6: set()}
    found = 0
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        if not line or line[0] in "#;" or line.startswith("//"):
            continue
        words = _words(line)
        nets = next((n for n in map(_networks, words) if n), [])       # some have a number or a date before it
        if not nets:
            out.skipped += bool(words)
            continue
        found += 1
        why = ""
        for net in nets:
            if net.prefixlen < (8 if net.version == 4 else 19):
                why = "too wide to be meant"
            else:
                why = next((w for n, w in never if n.version == net.version and n.overlaps(net)), "")
            if why:
                break
        if why:
            out.left_out.append((words[0], why))
        else:
            good[nets[0].version].update(nets)
    if not found or out.skipped > found:
        raise FirewallError(f"{name or 'that'} isn't a list of addresses" + (f": {out.skipped:,} lines have none" if out.skipped else ": it's empty"),
                            hint="it should have an address or a network on each line")
    nets = [n for v in (4, 6) for n in ipaddress.collapse_addresses(good[v])]
    if len(nets) > _MOST:
        raise FirewallError(f"{name or 'the list'} has {len(nets):,} networks: the most is {_MOST:,}")
    out.addresses = tuple(str(n.network_address) if n.num_addresses == 1 else str(n) for n in nets)
    return out


def _download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hearthglyph"}), timeout=30) as r:
        if not r.url.startswith("https://"):
            raise OSError("it was sent on to somewhere without https")
        return r.read(_BIGGEST + 1)


def fetch_list(what: str, get: "Callable[[str], bytes] | None" = None, today: "_dt.date | None" = None) -> str:
    """Fetch a published list: one of :data:`KNOWN` by name, or any by its https address. It gives the text to save, as it was
    published (whose it is included), under a line that says when it was fetched and from where.

    :param get: what downloads it (tests pass their own)

    :raises FirewallError: it couldn't be fetched, or isn't a list of addresses
    """
    known = KNOWN.get(what)
    if known is None and not what.startswith("https://"):
        raise FirewallError(f"there's no list called {what!r}", hint=f"it's one of {', '.join(KNOWN)}, or an address that starts with https://")
    if known is None and not re.fullmatch(r"https://[^\s\x00-\x1f]+", what):
        raise FirewallError("that isn't an address a list can be fetched from")
    urls = known.urls if known else (what,)
    parts = [f"# {known.about}\n# by {known.by}\n" if known else ""]
    for url in urls:
        try:
            data = (get or _download)(url)
        except (OSError, ValueError) as e:
            raise FirewallError(f"couldn't fetch {url}: {getattr(e, 'reason', None) or e}") from e
        if len(data) > _BIGGEST:
            raise FirewallError(f"couldn't fetch {url}: it's far too big")
        text = data.decode("utf-8", "replace")
        read_list(text, name=url)                                      # or it says what's wrong with it
        parts.append(f"# fetched {today or _dt.date.today()} from {url}\n" + "\n".join(text.splitlines()) + "\n")
    return "".join(parts)


def _shorter(text: str) -> str:
    """Text with its long lists of addresses cut down to the first few, to read."""
    one = r"'?[0-9a-f]*[.:][0-9a-f.:/]*'?"

    def cut(m: "re.Match[str]") -> str:
        got: Iterable[str] = re.findall(one, m[0])
        some = list(got)
        return ", ".join(some[:3]) + f", … and {len(some) - 3:,} more"
    return re.sub(rf"{one}(?:[,\s\\]+{one}){{12,}}", cut, text)
