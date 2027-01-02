"""Lists of known bad addresses, names, links and files, and detection rules that look for what's on them.

::

    fetch_bad_list("drop")                                  # a published list, only when you ask
    add_bad_list("from-a-friend.csv", level="high")         # or a file of any common kind
    for entry in look_up("203.0.113.9"):
        print(entry.text)
    rules = bad_rules()                                     # what hearthglyph detect, and a collector, look for

A list is kept in hearthglyph's own folder, and every event is looked up on this computer: nobody learns what's in your logs. Each list gives rules like any others. Its level is for what
isn't told apart any further: somebody who signed in from an address on it is ``high`` or more, and somebody who was kept out is ``low``, as every computer that can be reached from the
internet has those all day.

Lists are made by other people, and they're sometimes wrong. Addresses change hands too, so a list that's older than it's good for gives ``low`` alerts only, and says so.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import ipaddress
import json
import os
import re
import time as _time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

from ..errors import HearthglyphException
from .blocklist import _NEVER
from .blocklist import KNOWN as _FOR_FIREWALLS
from .logs import Event
from .sigma import RULE_LEVELS, Reason, SigmaRule, _Look, _source

__all__ = ["BadEntry", "BadList", "BadRule", "PublishedList", "PUBLISHED_LISTS", "BadListError", "read_bad_list", "add_bad_list", "fetch_bad_list", "remove_bad_list", "bad_lists", "bad_rules",
           "look_up", "service_key", "keep_service_key"]

KINDS = {"address": "addresses", "name": "names", "link": "links", "file": "files"}
_BIGGEST = 200_000_000                                                 # bytes of a download, or of a file
_BIGGEST_INSIDE = 1_500_000_000                                        # and of what's in a .zip
_BIGGEST_JSON = 100_000_000
_MOST = 500_000                                                        # entries of one list
_LONGEST = 2000
_DAY = 86_400


class BadListError(HearthglyphException):
    """A list can't be read, fetched or kept."""


@dataclass(frozen=True)
class PublishedList:
    """A published list that can be fetched by name: its ``title``, what's on it (``about``), whose it is (``by``), the ``urls`` it's in, the ``level`` of what it finds, for how many
    days it's ``good_for``, the service whose ``key`` it needs, if it does, and how often its makers want it fetched at most (``every``, in seconds)."""
    title: str
    about: str
    by: str
    urls: tuple[str, ...]
    level: str = "medium"
    good_for: int = 30
    key: str = ""
    every: int = 3600


_ABUSE_CH = "abuse.ch"
#: Where to get a key for a service that wants one.
KEY_PAGES = {_ABUSE_CH: "https://auth.abuse.ch/"}
#: The lists that :func:`fetch_bad_list` knows by name. None comes with hearthglyph.
PUBLISHED_LISTS = {
    "drop": PublishedList("Spamhaus DROP", "networks taken over or run by criminals", "The Spamhaus Project, https://www.spamhaus.org/drop/", _FOR_FIREWALLS["drop"].urls, "medium", 30, every=_DAY),
    "attackers": PublishedList("blocklist.de", "addresses that attacked somebody's server in the last two days", "blocklist.de, https://www.blocklist.de/en/export.html",
                               ("https://lists.blocklist.de/lists/all.txt",), "low", 7),
    "phishing": PublishedList("CERT Polska's warning list", "names of sites that trick people out of passwords and money", "CERT Polska, https://cert.pl/en/warning-list/",
                              ("https://hole.cert.pl/domains/v2/domains.txt",), "medium", 30),
    "malware": PublishedList("ThreatFox", "addresses, names, links and files of harmful software", "abuse.ch, https://threatfox.abuse.ch/",
                             ("https://threatfox-api.abuse.ch/v2/files/exports/{key}/full.csv.zip",), "high", 30, _ABUSE_CH),
    "links": PublishedList("URLhaus", "links that harmful software was downloaded from in the last 30 days", "abuse.ch, https://urlhaus.abuse.ch/",
                           ("https://urlhaus-api.abuse.ch/v2/files/exports/{key}/recent.csv",), "high", 30, _ABUSE_CH),
}


@dataclass(frozen=True)
class BadEntry:
    """Something on a list: its ``kind`` (``address``, ``name``, ``link`` or ``file``), its ``value``, what the list ``says`` about it, and ``since`` when, if it does. ``added`` is when it was
    first on the list here, in seconds since 1970, and ``list`` the list it's on."""
    kind: str
    value: str
    says: str = ""
    since: str = ""
    added: int = 0
    list: "BadList | None" = field(default=None, repr=False, compare=False)

    @property
    def text(self) -> str:
        """In a line: what it is, which list it's on and since when, and how old the list is."""
        return f"{self.value} {self._on()}"

    def _on(self) -> str:
        x = self.list
        what = self.says or (x.about if x else "")
        return f"is on the list “{x.title if x else ''}”" + (f" since {self.since}" if self.since else "") + (f": {what}" if what else "") + (f". The list is {x.age_words}" if x else "")


@dataclass
class BadList:
    """A list that's kept here. ``name`` is what to call it, ``title`` who it's by, or its file's name, ``about`` what's on it, and ``source`` where it's from: a file, or one of
    :data:`PUBLISHED_LISTS` if it's ``published``. ``level`` is how serious what it finds is, and it's ``good_for`` so many days after it was ``fetched`` (0 is for ever). ``counts`` says how many
    entries of each kind it has, and ``left_out`` how many it had that can't be meant, such as private networks."""
    name: str
    title: str = ""
    about: str = ""
    by: str = ""
    source: str = ""
    published: bool = False
    level: str = "medium"
    good_for: int = 0
    fetched: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    left_out: int = 0
    newest: int = 0                                                    # when its newest entry was first here
    notes: list[str] = field(default_factory=list)
    path: Path | None = field(default=None, repr=False)

    @property
    def count(self) -> int:
        """How many entries it has."""
        return sum(self.counts.values())

    @property
    def age(self) -> int:
        """How many days ago it was fetched, or read from its file."""
        return max(0, int((_time.time() - self.fetched) / _DAY))

    @property
    def age_words(self) -> str:
        """How old it is: ``3 days old``."""
        return "from today" if not self.age else f"{self.age:,} day{'s' * (self.age != 1)} old" + (", which is too old to go by much" if self.old else "")

    @property
    def old(self) -> bool:
        """Whether it's older than it's good for."""
        return bool(self.good_for) and self.age > self.good_for

    @property
    def what(self) -> str:
        """How many of what it has: ``1,486 addresses``."""
        return ", ".join(f"{n:,} {KINDS[k] if n != 1 else k}" for k, n in self.counts.items() if n) or "nothing"

    @property
    def text(self) -> str:
        """In a line."""
        return f"{self.title}: {self.what}, {self.age_words}" + (f". Left out: {self.left_out:,} that can't be meant, such as private networks" if self.left_out else "")

    def entries(self) -> Iterator[BadEntry]:
        """What's on it.

        :raises BadListError: its file can't be read
        """
        for kind, value, says, since, added in _kept(self):
            yield BadEntry(kind, value, says, since, added, self)

    def to_dict(self) -> dict[str, Any]:
        """It, ready for JSON, without its entries."""
        return {"name": self.name, "title": self.title, "about": self.about, "by": self.by, "source": self.source, "published": self.published, "level": self.level, "good_for_days": self.good_for,
                "fetched": _dt.datetime.fromtimestamp(self.fetched, _dt.timezone.utc).isoformat(), "old": self.old, "counts": self.counts, "left_out": self.left_out}


# -------------------------------------------------------------------- one value
_HASH = re.compile(r"(?:[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64})")
_LINK = re.compile(r"[a-z][a-z0-9+.-]{1,9}://([^/?#\s\"'<>|]+)([^#\s\"'<>|]*)", re.I)
_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")
_ENDING = re.compile(r"[a-z][a-z0-9-]*[a-z0-9]")
_PORTS = {"http": ":80", "https": ":443", "ftp": ":21"}


def _name(text: str) -> str:
    """A computer's name, as it's compared, or "" if it isn't one."""
    t = text.strip().rstrip(".").lower()
    if not t.isascii():
        try:
            t = t.encode("idna").decode("ascii")
        except UnicodeError:
            return ""
    if not 4 <= len(t) <= 253 or "." not in t:
        return ""
    labels = t.split(".")
    return t if all(map(_LABEL.fullmatch, labels)) and _ENDING.fullmatch(labels[-1]) else ""


def _network(text: str) -> "ipaddress.IPv4Network | ipaddress.IPv6Network | None":
    """An address or a network, with a port or without."""
    t = text.strip()
    if not t or len(t) > 60 or "." not in t and ":" not in t or t[0] not in "0123456789abcdefABCDEF:[":
        return None
    if t[0] == "[":
        t, _, rest = t[1:].partition("]")
        if rest and not re.fullmatch(r":\d{1,5}", rest):
            return None
    elif t.count(":") == 1:
        t, _, port = t.partition(":")
        if not port.isdigit():
            return None
    try:
        net = ipaddress.ip_network(t.partition("%")[0], strict=False)
    except ValueError:
        return None
    if net.version == 6 and net.prefixlen >= 96 and (m := net.network_address.ipv4_mapped):
        return ipaddress.ip_network((int(m), net.prefixlen - 96))
    return net


def _host(text: str) -> str:
    """What's between :// and the path, without who signs in there and without the port."""
    host = text.rpartition("@")[2]
    return host[1:].partition("]")[0] if host[:1] == "[" else host.partition(":")[0]


def _link(text: str) -> str:
    """A link as it's compared: whether it's https doesn't matter, nor do capitals in the host."""
    m = _LINK.match(text)
    if not m:
        return ""
    host = m[1].rpartition("@")[2].lower().removesuffix(_PORTS.get(text.partition(":")[0].lower(), " "))
    return host + (m[2] if m[2][:1] == "/" else "/" + m[2])


def _armed(text: str) -> str:
    """A value as it was before somebody made it harmless to click: ``hxxp://bad[.]example``."""
    t = text.strip().strip("\"'`,;").strip()
    if "[" in t or "(" in t or "{" in t:
        t = re.sub(r"[\[({](\.|dot|:|://|@|at)[\])}]", lambda m: {"dot": ".", "at": "@"}.get(m[1].lower(), m[1]), t, flags=re.I)
    return re.sub(r"^h(?:xx|tt|XX|\*\*)p(s?)://", r"http\1://", t, flags=re.I)


def _value(text: str) -> "list[tuple[str, str]] | None":
    """The kind of a value and how it's kept, or None if it's nothing that's known. It's empty if it can't be meant."""
    t = _armed(text)
    if "://" in t:
        link = t.split()[0]
        return [("link", link[:_LONGEST])] if _link(link) and len(link) <= _LONGEST else None
    if _HASH.fullmatch(t.lower()):
        return [("file", t.lower())]
    net = _network(t)
    nets = [net] if net is not None else []
    if not nets and "-" in t and "." in t:
        first, _, last = t.partition("-")
        try:
            nets = [*ipaddress.summarize_address_range(ipaddress.ip_address(first.strip()), ipaddress.ip_address(last.strip()))]   # type: ignore[type-var]
        except (ValueError, TypeError):
            pass
    if nets:
        if any(n.prefixlen < (8 if n.version == 4 else 19) or any(x.version == n.version and x.overlaps(n) for x in _NEVER) for n in nets):       # type: ignore[arg-type]
            return []
        return [("address", str(n.network_address) if n.num_addresses == 1 else str(n)) for n in nets]
    t = re.sub(r"^(?:\|\||\*\.|\.)|\^.*$", "", t)                      # as lists for blockers and for name servers write it
    name = _name(t)
    return [("name", name)] if name else None


# -------------------------------------------------------------------- a list of any kind
_Entry = tuple[str, str, str, str]                                     # the kind, the value, what's said about it, and since when
_VALUES = ("ioc_value", "ioc", "indicator", "indicator_value", "observable", "value", "url", "domain", "hostname", "fqdn", "cidr", "network", "ip", "ip_address", "ipaddress", "address", "dst_ip", "src_ip",
           "sha256_hash", "sha256", "sha1_hash", "sha1", "md5_hash", "md5", "hash", "file_hash")
_SAYS = ("malware_printable", "malware", "threat", "threat_type", "signature", "description", "comment", "tags", "category", "name")
_SINCE = ("first_seen_utc", "first_seen", "dateadded", "date_added", "firstseen", "added", "created", "valid_from", "date")
_STIX = re.compile(r"\[\s*(?:ipv4-addr|ipv6-addr|domain-name|url|file):(?:value|hashes\.[^\s=]+)\s*=\s*'((?:[^'\\]|\\.)*)'\s*\]")
_MISP = ("ip-src", "ip-dst", "ip-src|port", "ip-dst|port", "domain", "hostname", "domain|ip", "hostname|port", "url", "md5", "sha1", "sha256", "filename|md5", "filename|sha1", "filename|sha256")


def _clean(text: Any, most: int = 120) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)[:most * 4]).split())[:most]


def _day(text: Any) -> str:
    m = re.match(r"\s*(\d{4}-\d\d-\d\d)", str(text or ""))
    return m[1] if m else ""


class _Found:
    """What's been read of a list: its entries, and how much of it was none."""

    def __init__(self, since: str = "", most: int = _MOST) -> None:
        self.entries: dict[tuple[str, str], tuple[str, str]] = {}
        self.left_out = self.skipped = self.seen = 0
        self.oldest, self.most = since, most
        self.full = False

    def put(self, value: Any, says: str = "", since: str = "") -> bool:
        """Take a value, if it's one of a kind that's known."""
        got = _value(str(value)) if value not in (None, "") else None
        if got is None:
            return False
        self.seen += 1
        self.left_out += not got
        if since and self.oldest and since < self.oldest:
            return True
        for one in got:
            if len(self.entries) >= self.most and one not in self.entries:
                self.full = True
                break
            self.entries.setdefault(one, (says, since))
        return True


def _in_record(got: dict[str, Any], out: _Found) -> bool:
    """Take what's in a record with names, such as a row of a table. False if there's no value in it."""
    low = {str(k).strip().lower(): v for k, v in got.items() if k is not None and isinstance(v, (str, int, float, list))}
    confidence = str(low.get("confidence_level") or "")
    if confidence.isdigit() and int(confidence) < 50:                  # its makers aren't sure themselves
        out.seen += 1
        return True
    says = next((_clean(", ".join(map(str, v)) if isinstance(v, list) else v) for k in _SAYS if (v := low.get(k)) and str(v).strip().lower() not in ("none", "n/a", "unknown malware")), "")
    since = next((d for k in _SINCE if (d := _day(low.get(k)))), "")
    some = [out.put(low[k], says, since) for k in _VALUES if k in low]
    return any(some)


def _in_json(got: Any, out: _Found, deep: int = 0) -> None:
    if isinstance(got, list):
        for x in got:
            if isinstance(x, str):
                out.skipped += not out.put(x)
            else:
                _in_json(x, out, deep + 1)
    elif isinstance(got, dict) and deep < 12:
        if got.get("type") == "indicator" and "pattern" in got:        # STIX
            until = _day(got.get("valid_until"))
            if got.get("revoked") or until and until < f"{_dt.datetime.now(_dt.timezone.utc):%Y-%m-%d}":
                return
            pattern = str(got["pattern"])
            parts = _STIX.findall(pattern)
            alone = parts and not re.search(r"\]\s*(AND|FOLLOWEDBY)\b", pattern)
            if not alone:                                              # several things that only mean something together
                out.skipped += 1
            for x in parts if alone else ():
                out.put(re.sub(r"\\(.)", r"\1", x), _clean(got.get("name") or got.get("description") or ""), _day(got.get("valid_from")))
        elif got.get("type") in _MISP and "value" in got:              # MISP
            if got.get("to_ids", True) not in (False, "0", 0):
                kinds, values = str(got["type"]).split("|"), str(got["value"]).split("|")
                value = values[-1] if kinds[0] == "filename" else values[0]
                when = got.get("timestamp")
                out.skipped += not out.put(value, _clean(got.get("comment") or ""), f"{_dt.datetime.fromtimestamp(int(when), _dt.timezone.utc):%Y-%m-%d}" if str(when).isdigit() and len(str(when)) < 12 else "")
        elif not _in_record(got, out):
            for v in got.values():
                if isinstance(v, (list, dict)):
                    _in_json(v, out, deep + 1)


def _header(line: str) -> "list[str] | None":
    """The names of a table's columns, if that's what a line has. Some have it after a #."""
    cells = [x.strip().strip('"').lower() for x in re.split(r"[,;\t]", line.lstrip("# ").strip())]
    return cells if len(cells) > 1 and any(x in _VALUES for x in cells) and not any(_value(x) for x in cells) else None


def _read(lines: Iterable[str], out: _Found) -> None:
    """Read a list, whatever kind it is."""
    names: "list[str] | None" = None
    comma = ","
    at = iter(lines)
    for n, line in enumerate(at):
        line = line.strip().lstrip("\ufeff")
        if not line:
            continue
        if line[0] in "{[" and not (line[0] == "[" and re.match(r"\[[0-9a-fA-F:.]+\]", line)):
            try:
                one = json.loads(line)
            except (ValueError, RecursionError):
                if out.seen:
                    out.skipped += 1
                    continue
                rest, size = [line], 0                                 # it's all one
                for x in at:
                    size += len(x)
                    if size > _BIGGEST_JSON:
                        raise BadListError("it's far too big") from None
                    rest.append(x)
                try:
                    one = json.loads("\n".join(rest))
                except (ValueError, RecursionError):
                    raise BadListError("it begins like JSON, but it isn't") from None
            _in_json(one, out)
            continue
        if names is None and (got := _header(line)):
            names = got
            comma = max(",;\t", key=line.count)
            continue
        if line[0] in "#;!" or line.startswith("//"):
            continue
        if names is not None:
            try:
                cells = next(csv.reader([line], delimiter=comma, skipinitialspace=True))
            except (csv.Error, StopIteration):
                out.skipped += 1
                continue
            out.skipped += not _in_record(dict(zip(names, cells)), out)
            continue
        body, _, note = re.sub(r"\s[#;]+", "\0", line, count=1).partition("\0")
        words = [x for x in re.split(r"[\s,;]+", body.replace(" - ", "-")) if x][:4]
        if len(words) > 1 and words[0] in ("0.0.0.0", "127.0.0.1", "::", "::1"):        # a hosts file
            words = words[1:2]
        out.skipped += not any(out.put(x, _clean(note)) for x in words)


def _lines(data: "bytes | Path") -> Iterator[str]:
    """The lines of a file, or of the files in a .zip."""
    f: Any = io.BytesIO(data) if isinstance(data, bytes) else data.open("rb")
    with f:
        head = f.read(4)
        f.seek(0)
        if head[:4] != b"PK\3\4":
            yield from io.TextIOWrapper(f, encoding="utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="replace")
            return
        left = _BIGGEST_INSIDE
        with zipfile.ZipFile(f) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                with z.open(info) as inside:
                    for line in io.TextIOWrapper(inside, encoding="utf-8", errors="replace"):
                        left -= len(line)
                        if left < 0:
                            raise BadListError("what's in the .zip is far too big")
                        yield line


def _read_all(parts: "Sequence[bytes | Path]", name: str, since: str = "") -> _Found:
    out = _Found(since)
    try:
        for data in parts:
            _read(_lines(data), out)
    except BadListError as e:
        raise BadListError(f"can't read {name}: {e.message}") from None
    except (OSError, EOFError, RuntimeError, NotImplementedError, zipfile.BadZipFile) as e:
        raise BadListError(f"can't read {name}: {getattr(e, 'strerror', None) or e}") from None
    if out.skipped > out.seen:
        raise BadListError(f"{name} isn't a list of addresses, names, links or files: {out.skipped:,} lines have none", hint="it should have one on each line, or be a table whose columns have names, STIX or MISP")
    return out


def read_bad_list(source: "str | Path") -> list[BadEntry]:
    """Read a list without keeping it: a file with an address, a network, a name, a link or a file's hash (MD5, SHA-1 or SHA-256) on each line, a hosts file, a table (CSV) whose columns have
    names, JSON, STIX 2, or what MISP saves. In a .zip too.

    :raises BadListError: it isn't one
    """
    got = _read_all([Path(source).expanduser()], str(source))
    return [BadEntry(kind, value, says, since) for (kind, value), (says, since) in got.entries.items()]


# ------------------------------------------------------------------- keeping them
def _folder() -> Path:
    from ..term.store import data_dir
    return data_dir("hearthglyph", create=False) / "known-bad"


_META = ("title", "about", "by", "source", "published", "level", "good_for", "fetched", "counts", "left_out", "newest", "notes")


class _Gone(BadListError):
    """A list was taken away between being named and being read: another window did, or the screen while a collector reads."""

    def __init__(self, name: str) -> None:
        super().__init__(f"there's no list called {name}", hint="hearthglyph detect --known-bad shows those there are")


def _patiently(do: Callable[[], Any]) -> Any:
    """Open or delete a list. Windows refuses that while another program is replacing it or reading it, so there it's tried again for a second or so."""
    from ..term import store
    for n in range(7):
        try:
            return do()
        except PermissionError:
            if not store.RETRY_REPLACE:
                raise
            _time.sleep(0.01 * 2 ** n)
    return do()


def _write(path: Path, lines: Iterable[str]) -> None:
    from ..term.store import _replace
    from .logstore import _private_file
    new = path.with_name(f"{path.name}.{os.getpid()}.new")
    try:
        new.unlink(missing_ok=True)
        _private_file(new)
        with new.open("w", encoding="utf-8", newline="\n") as f:
            f.writelines(lines)
        _replace(new, path)
    except OSError as e:
        raise BadListError(f"can't write {path}: {e.strerror or e}") from None
    finally:
        new.unlink(missing_ok=True)


def _kept(x: BadList) -> Iterator[tuple[str, str, str, str, int]]:
    """The entries in a list's file."""
    assert x.path is not None
    try:
        path = x.path
        with _patiently(lambda: path.open(encoding="utf-8", newline="\n")) as f:
            next(f, None)
            for line in f:
                kind, value, says, since, added = line.rstrip("\n").split("\t")
                yield kind, value, says, since, int(added)
    except FileNotFoundError:
        raise _Gone(x.name) from None
    except (OSError, ValueError) as e:
        raise BadListError(f"the list {x.name} is damaged: {getattr(e, 'strerror', None) or 'it was cut short, or changed'}", hint=f"hearthglyph detect --forget-list {x.name} takes it away") from None


def _open(path: Path) -> BadList:
    try:
        with _patiently(lambda: path.open(encoding="utf-8")) as f:
            got = json.loads(f.readline(100_000))
        out = BadList(path.stem, path=path, **{k: got[k] for k in _META})
        if out.level not in RULE_LEVELS or not isinstance(out.counts, dict) or not isinstance(out.fetched, int):
            raise ValueError
        return out
    except FileNotFoundError:
        raise _Gone(path.stem) from None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise BadListError(f"the list {path.stem} is damaged" + (f": {e.strerror}" if isinstance(e, OSError) else ""), hint=f"hearthglyph detect --forget-list {path.stem} takes it away") from None


def bad_lists(problems: "list[str] | None" = None) -> list[BadList]:
    """The lists that are kept here, by name.

    :param problems: what's wrong with those that can't be read is added to it. Without it, they're an error
    :raises BadListError: one of them is damaged
    """
    out = []
    for path in sorted(_folder().glob("*.list")):
        try:
            out.append(_open(path))
        except _Gone:
            continue
        except BadListError as e:
            if problems is None:
                raise
            problems.append(e.message)
    return out


def _the(name: str) -> BadList:
    path = _folder() / f"{name}.list"
    if not re.fullmatch(r"[\w.-]{1,60}", name) or not path.is_file():
        raise _Gone(name)
    return _open(path)


def _keep(out: BadList, got: _Found) -> BadList:
    """Write a list down. What was on it before keeps the time it came."""
    if not got.entries:
        raise BadListError(f"there's nothing on the list {out.title}" + (f" that can be meant: {got.left_out:,} of its entries are private networks, or far too wide" if got.left_out else ""))
    path = _folder() / f"{out.name}.list"
    before: dict[tuple[str, str], int] = {}
    if path.is_file():
        try:
            before = {(k, v): added for k, v, _, _, added in _kept(_open(path))}
        except BadListError:
            pass
    now = int(_time.time())
    out.counts = {k: sum(1 for kind, _ in got.entries if kind == k) for k in KINDS}
    out.left_out, out.fetched, out.path = got.left_out, now, path
    out.newest = max(before.get(x, now) for x in got.entries)
    out.notes = [f"it has more than {_MOST:,} entries, and only the first {_MOST:,} are used"] if got.full else []
    head = json.dumps({k: getattr(out, k) for k in _META}) + "\n"
    _write(path, [head, *(f"{k}\t{v}\t{says}\t{since}\t{before.get((k, v), now)}\n" for (k, v), (says, since) in got.entries.items())])
    return out


def add_bad_list(source: "str | Path", name: str = "", level: str = "", about: str = "") -> BadList:
    """Read a list from a file, as for :func:`read_bad_list`, and keep it. If there's one with that name it's replaced.

    :param name: what to call it (the file's name, unless you say)
    :param level: how serious what it finds is: one of ``informational low medium high critical`` (``medium``, or as it was)
    :param about: what's on it, in a few words
    :raises BadListError: it can't be read, or has nothing in it
    """
    path = Path(os.path.abspath(Path(source).expanduser()))
    name = name or re.sub(r"[^\w.-]+", "-", path.stem).strip(".-")[:60] or "list"
    if not re.fullmatch(r"[\w-][\w.-]{0,59}", name):
        raise BadListError(f"{name!r} can't be a list's name", hint="letters, numbers, - and _")
    if name in PUBLISHED_LISTS:
        raise BadListError(f"{name} is the name of a published list", hint="give yours another name")
    if level and level not in RULE_LEVELS:
        raise BadListError(f"there's no level {level}", hint=f"there are {', '.join(RULE_LEVELS)}")
    if not path.is_file():
        raise BadListError(f"{source} is a folder" if path.is_dir() else f"there's no file called {source}")
    if path.stat().st_size > _BIGGEST:
        raise BadListError(f"{source} is far too big")
    try:
        old = _the(name)
    except BadListError:
        old = BadList(name)
    got = _read_all([path], str(source))
    return _keep(BadList(name, name, _clean(about) or old.about, "", str(path), False, level or old.level), got)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hearthglyph"}), timeout=60) as r:
        if not r.url.startswith("https://"):
            raise ValueError("it was sent on to somewhere without https")
        return r.read(_BIGGEST + 1)


def fetch_bad_list(name: str, get: "Callable[[str], bytes] | None" = None, key: str = "") -> BadList:
    """Get a published list, or read one of yours from its file again. What there was is only let go of once the new one is there and can be read.

    :param name: one of :data:`PUBLISHED_LISTS`, or a list that's here
    :param get: what downloads it (tests pass their own)
    :param key: the key for its service, if it needs one (the one that :func:`keep_service_key` kept, unless you say)
    :raises BadListError: it couldn't be fetched, or isn't a list
    """
    it = PUBLISHED_LISTS.get(name)
    if it is None:
        try:
            mine = _the(name)
        except BadListError:
            raise BadListError(f"there's no list called {name}", hint=f"the published ones are {', '.join(PUBLISHED_LISTS)}. --add-list adds one from a file") from None
        return add_bad_list(mine.source, name)
    key = (key or service_key(it.key)).strip() if it.key else ""
    if it.key and not key:
        raise BadListError(f"{it.title} needs a key from {it.key}", hint=f"{KEY_PAGES[it.key]} gives one")
    if key and not re.fullmatch(r"[\w-]{8,200}", key):
        raise BadListError(f"that isn't a key from {it.key}", hint=f"{KEY_PAGES[it.key]} gives one")
    parts = []
    for url in it.urls:
        where = url.partition("/{key}")[0]                             # the key isn't for showing
        try:
            data = (get or _download)(url.replace("{key}", key))
        except urllib.error.HTTPError as e:
            raise BadListError(f"couldn't fetch {where}: it answered {e.code}" + (", so it may not know that key" if key and e.code in (401, 403, 404) else ", so it wants to be asked less often" if e.code == 429 else ""),
                               hint="--new-list-key asks for another" if key and e.code in (401, 403, 404) else None) from None
        except (OSError, ValueError) as e:
            said = str(getattr(e, "reason", None) or e)
            raise BadListError(f"couldn't fetch {where}: {said.replace(key, 'the key') if key else said}") from None
        if len(data) > _BIGGEST:
            raise BadListError(f"couldn't fetch {where}: it's far too big")
        parts.append(data)
    got = _read_all(parts, f"what came back for {it.title}", f"{_dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=180):%Y-%m-%d}" if it.key else "")
    return _keep(BadList(name, it.title, it.about, it.by, it.urls[0].partition("/{key}")[0], True, it.level, it.good_for), got)


def too_soon(name: str) -> str:
    """Why a published list shouldn't be fetched again yet, or "" if it can be: its makers say how often is often enough."""
    it = PUBLISHED_LISTS.get(name)
    try:
        left = it.every - (_time.time() - _the(name).fetched) if it else 0
    except BadListError:
        return ""
    return f"{it.title} was fetched less than {'a day' if it.every == _DAY else 'an hour'} ago, and its makers ask for no more than that" if it and left > 0 else ""


def remove_bad_list(name: str) -> None:
    """Take a list away. The alerts it gave stay.

    :raises BadListError: there's none with that name
    """
    path = _folder() / f"{name}.list"
    if not re.fullmatch(r"[\w.-]{1,60}", name) or not path.is_file():
        raise _Gone(name)
    try:
        _patiently(path.unlink)
    except FileNotFoundError:
        raise _Gone(name) from None
    except OSError as e:
        raise BadListError(f"can't delete {path}: {e.strerror or e}") from None


def _keys() -> Path:
    return _folder() / "keys.json"


def service_key(service: str) -> str:
    """The key that's kept for a service, or nothing."""
    try:
        return str(json.loads(_keys().read_text(encoding="utf-8")).get(service) or "")
    except (OSError, ValueError, AttributeError):
        return ""


def keep_service_key(service: str, key: str) -> None:
    """Keep the key for a service, in a file that only this account can read. An empty one takes it away."""
    try:
        got = json.loads(_keys().read_text(encoding="utf-8"))
        got = got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        got = {}
    got[service] = key.strip()
    _write(_keys(), [json.dumps({k: v for k, v in got.items() if v}, indent=2) + "\n"])


# ------------------------------------------------------------- looking things up
_Row = tuple[int, str, str, str, int]                                  # which list, the value, what's said, since when, and when it came
_Match = tuple[str, str, str, _Row]                                    # the kind, the field, what the field has, and the entry


class _Index:
    """What's on the lists, ready to be looked up.

    :param after: only what came after then, in seconds since 1970
    :param until: and not after then
    """

    def __init__(self, lists: Sequence[BadList], after: int = 0, until: "int | None" = None, problems: "list[str] | None" = None) -> None:
        self.lists = list(lists)
        self.nets: dict[int, dict[int, dict[int, tuple[_Row, ...]]]] = {4: {}, 6: {}}
        self.by: dict[str, dict[str, tuple[_Row, ...]]] = {"name": {}, "link": {}, "file": {}}
        self.kinds: list[set[str]] = []
        words: dict[str, str] = {}                                     # the same few are said again and again
        for n, x in enumerate(self.lists):
            kinds: set[str] = set()
            try:
                for kind, value, says, since, added in _kept(x):
                    if added <= after or until is not None and added > until:
                        continue
                    row = (n, value, words.setdefault(says, says), words.setdefault(since, since), added)
                    if kind == "address":
                        net = ipaddress.ip_network(value)
                        there: dict[Any, tuple[_Row, ...]] = self.nets[net.version].setdefault(net.prefixlen, {})
                        key: Any = int(net.network_address) >> net.max_prefixlen - net.prefixlen
                    else:
                        there, key = self.by[kind], _link(value) if kind == "link" else value
                    there[key] = (*there[key], row) if key in there else (row,)
                    kinds.add(kind)
            except _Gone:
                pass
            except (ValueError, KeyError, BadListError) as e:
                if problems is None:
                    raise e if isinstance(e, BadListError) else BadListError(f"the list {x.name} is damaged") from None
                problems.append(e.message if isinstance(e, BadListError) else f"the list {x.name} is damaged")
            self.kinds.append(kinds)
        self._words = bool(self.by["name"] or self.by["file"])
        self._links = bool(self.by["link"] or self.by["name"] or self.nets[4] or self.nets[6])

    def address(self, text: str) -> tuple[_Row, ...]:
        net = _network(text) if any(self.nets.values()) else None
        if net is None or net.num_addresses != 1:
            return ()
        value, out = int(net.network_address), ()                      # type: ignore[var-annotated]
        for size, there in self.nets[net.version].items():
            out += there.get(value >> net.max_prefixlen - size, ())
        return out

    def name(self, text: str) -> tuple[_Row, ...]:
        """A name, or one above it: ``www.bad.example`` is ``bad.example``'s."""
        out, t = (), text.lower().strip(".")                           # type: ignore[var-annotated]
        names = self.by["name"]
        while "." in t:
            out += names.get(t, ())
            t = t.partition(".")[2]
        return out

    def matches(self, event: Event) -> list[_Match]:
        """What in an event is on a list."""
        out: dict[tuple[str, int], _Match] = {}

        def add(kind: str, field: str, value: str, rows: tuple[_Row, ...]) -> None:
            for row in rows:
                out.setdefault((kind, row[0]), (kind, field, value, row))
        if event.address:
            add("address", "address", event.address, self.address(event.address))
        for name, text in _texts(event):
            if name != "message" and len(text) < 60 and "version" not in name.lower():
                add("address", name, text, self.address(text))
            if self._links and "://" in text:
                for m in _LINK.finditer(text):
                    add("link", name, m[0], self.by["link"].get(_link(m[0]), ()))
                    host = _host(m[1])
                    add("address", name, host, self.address(host))
            if self._words and len(text) > 3:
                for word in _WORD.findall(text):
                    if len(word) in (32, 40, 64) and (rows := self.by["file"].get(word.lower())):
                        add("file", name, word, rows)
                    if "." in word and len(word) < 254 and (rows := self.name(word)):
                        add("name", name, word.strip("."), rows)
        return list(out.values())

    def entry(self, kind: str, row: _Row) -> BadEntry:
        return BadEntry(kind, row[1], row[2], row[3], row[4], self.lists[row[0]])


_WORD = re.compile(r"[\w.-]{4,}")


def _texts(event: Event) -> Iterator[tuple[str, str]]:
    """Every text in an event, with the field it's in. What's very long is only looked at where it begins."""
    left = [(k, v, 0) for k, v in reversed(event.more.items())]
    while left:
        name, v, deep = left.pop()
        if isinstance(v, str):
            yield name, v[:20_000]
        elif isinstance(v, dict) and deep < 6:
            left += [(f"{name}.{k}", x, deep + 1) for k, x in list(v.items())[:200]]
        elif isinstance(v, list) and deep < 6:
            left += [(name, x, deep + 1) for x in v[:200]]
    if event.message:
        yield "message", event.message[:20_000]


def look_up(value: str, lists: "Sequence[BadList] | None" = None) -> list[BadEntry]:
    """What lists say about an address, a name, a link or a file's hash. A name is looked up with those above it, and a link with its host.

    :param lists: the lists (those that are kept here, unless you say)
    :raises BadListError: it's none of these
    """
    got = _value(value)
    t = _armed(value)
    if got is None and _network(t) is None:
        raise BadListError(f"{value!r} isn't an address, a name, a link or a file's hash")
    index = _Index(bad_lists() if lists is None else lists)
    if got and got[0][0] == "file":
        return [index.entry("file", r) for r in index.by["file"].get(got[0][1], ())]
    out = []
    if got and got[0][0] == "link":
        out = [index.entry("link", r) for r in index.by["link"].get(_link(t), ())]
        m = _LINK.match(t)
        assert m is not None
        t = _host(m[1])
    return out + [index.entry("address", r) for r in index.address(t)] + [index.entry("name", r) for r in index.name(_name(t))]


# ----------------------------------------------------------------- the rules
_HOW = {
    "in": ("Signed in from an address on a list", "Somebody signed in from an address that's on a list of bad ones. If it wasn't you, or somebody you know, change that account's password and look at what was done since.",
           "{} and what: sign-in"),
    "out": ("Kept out: an address on a list", "An address that's on a list of bad ones tried something here, and was kept out. Any computer that can be reached from the internet has those all day.",
            "{} and what: sign-in-failed, request-refused or blocked"),
    "address": ("An address on a list", "Something here had to do with an address that's on a list of bad ones. If this computer went there by itself, find out which program did.", "{}"),
    "name": ("A name on a list", "A computer's name that's on a list of bad ones was looked up, or is in what happened. Somebody may have followed a link, or a program may be at it.", "{}"),
    "link": ("A link on a list", "A link that's on a list of bad ones was opened, or is in what happened. Look at what was downloaded, and whether it was opened.", "{}"),
    "file": ("A file on a list", "A file whose contents are on a list of bad ones is on this computer, or ran. Don't open it, and let a virus scanner look at it.", "{}"),
}
_KEPT_OUT = ("sign-in-failed", "request-refused", "blocked")


@dataclass
class BadRule(SigmaRule):
    """A detection rule that finds what's on one list: there's one for each kind of thing on it, and for addresses, one for who signed in and one for who was kept out."""
    bad: BadList = field(default_factory=lambda: BadList(""))
    how: str = "address"
    _index: "_Index | None" = field(default=None, repr=False)
    _which: int = 0

    def _match(self, look: _Look) -> "_Match | None":
        assert self._index is not None
        key = ("known bad", id(self._index))
        got = look.found.get(key)
        if got is None:
            got = look.found[key] = tuple(self._index.matches(look.event))
        e = look.event
        for m in got:
            if m[3][0] == self._which:
                how = m[0]
                if how == "address" and m[1] == "address":
                    how = "in" if e.what == "sign-in" else "out" if e.what in _KEPT_OUT and e.more.get("direction") != "out" else how
                if how == self.how:
                    return m
        return None

    def fits(self, event: "Event | _Look") -> bool:
        """Whether something in an event is on the list."""
        return self._match(event if isinstance(event, _Look) else _Look(event)) is not None

    def why(self, event: Event) -> list[Reason]:
        """What in the event is on the list, and what the list says about it."""
        m = self._match(_Look(event))
        if m is None or self._index is None:
            return []
        entry = self._index.entry(m[0], m[3])
        return [Reason(m[1], m[2], _said(m, entry))]

    def tells(self, event: Event) -> tuple[str, str, str]:
        """What to say about an event it found: in a line, and the field and the value that are on the list."""
        m = self._match(_Look(event))
        if m is None or self._index is None:
            return "", "", ""
        entry = self._index.entry(m[0], m[3])
        return f"{m[2][:300]} {_said(m, entry)}", m[1], m[2]

    def parts(self) -> list[tuple[str, str]]:
        """What it looks for, in words."""
        return [("on the list", f"{self.bad.what}: {self.bad.about or self.bad.source}")]


def _said(m: _Match, entry: BadEntry) -> str:
    """What's said about what an event has, which can be a part of what's on the list."""
    wider = m[0] == "address" and "/" in entry.value or m[0] == "name" and m[2].lower().strip(".") != entry.value
    return (f"{'is in' if m[0] == 'address' else 'belongs to'} {entry.value}, which " if wider else "") + entry._on()


def _rules(index: _Index) -> list[BadRule]:
    out = []
    for n, x in enumerate(index.lists):
        for how, (title, about, when) in _HOW.items():
            kind = "address" if how in ("in", "out") else how
            if kind not in index.kinds[n]:
                continue
            at = RULE_LEVELS.index(x.level)
            at = (max(at, 3) if not x.old else 2) if how == "in" else min(at, 1) if how == "out" or x.old else at
            out.append(BadRule(f"{title}: {x.title}", RULE_LEVELS[at], id=f"known-bad {x.name} {how}", status="", description=about, author=x.by.partition(", https")[0] or "your own list",
                               references=[x.by[x.by.index("https"):]] if "https" in x.by else [], path="",
                               false_positives=["Lists are sometimes wrong, and an address is somebody else's later. One address can be many people's, or many sites'"],
                               detection={"condition": when.format("something in it is on the list" if how not in ("in", "out") else "its address is on the list")},
                               _source=_source({"product": "hearthglyph"}), for_log="events of any kind", bad=x, how=how, _index=index, _which=n))
    return out


def bad_rules(lists: "Sequence[BadList] | None" = None, after: int = 0, until: "int | None" = None, problems: "list[str] | None" = None) -> list[BadRule]:
    """Detection rules that find what's on lists: :func:`~hearthglyph.bench.rulesets.load_rules` has them too.

    :param lists: the lists (those that are kept here, unless you say)
    :param after: only look for what came on the lists after then, in seconds since 1970
    :param until: and not after then
    :param problems: as for :func:`bad_lists`
    """
    return _rules(_Index(bad_lists(problems) if lists is None else lists, after, until, problems))


def _stamp() -> tuple[object, ...]:
    """Something that's different once a list was added, changed or taken away. A list that gets too old changes it too."""
    out = []
    for path in sorted(_folder().glob("*.list")):
        try:
            st = path.stat()
            out.append((path.name, st.st_size, st.st_mtime_ns, _open(path).old))
        except (OSError, BadListError):
            continue
    return tuple(out)
