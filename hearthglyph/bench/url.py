"""Looking at a URL before trusting it: what each part really is, what's hidden in it, whether its
name imitates another, and the warning signs, weighed and explained.

    from hearthglyph.bench.url import assess

    a = assess("hxxps://paypa1.com.account-verify[.]top/login?next=https%3A%2F%2Fevil.example")
    a.score, a.verdict            # 85, 'suspicious'
    for s in a.signs: print(s)    # each with its weight and the reason

Everything here works offline: nothing is fetched or looked up. Your own domains (``own=``) are
compared against, so a lookalike of your company's name stands out.
"""
from __future__ import annotations

import base64
import csv
import io
import ipaddress
import json
import math
import re
import unicodedata
import urllib.parse
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from ..errors import HearthValueError
from .suffixes import FREE_HOSTING, split_domain

__all__ = ["Sign", "Assessment", "assess", "assess_many", "defang", "refang", "defang_text", "extract_indicators",
           "extract_urls", "parse_ip",
           "skeleton", "lookalike", "WELL_KNOWN", "SHORTENERS", "report_csv", "report_json", "report_markdown",
           "UrlError"]


class UrlError(HearthValueError):
    """Something that can't be read as a URL."""


#: Domains often imitated in phishing; lookalikes of these (and of your own) are flagged.
WELL_KNOWN = [
    "google.com", "gmail.com", "youtube.com", "microsoft.com", "microsoftonline.com", "office.com", "outlook.com",
    "live.com", "apple.com", "icloud.com", "amazon.com", "paypal.com", "facebook.com", "instagram.com",
    "whatsapp.com", "linkedin.com", "twitter.com", "x.com", "netflix.com", "dropbox.com", "docusign.com",
    "adobe.com", "github.com", "gitlab.com", "slack.com", "zoom.us", "okta.com", "salesforce.com", "chase.com",
    "wellsfargo.com", "bankofamerica.com", "citibank.com", "americanexpress.com", "coinbase.com", "binance.com",
    "steamcommunity.com", "steampowered.com", "roblox.com", "discord.com", "telegram.org", "dhl.com", "fedex.com",
    "ups.com", "usps.com", "irs.gov", "ebay.com", "walmart.com", "yahoo.com", "wetransfer.com", "sharepoint.com",
]

SHORTENERS = {"bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "is.gd", "buff.ly", "rebrand.ly", "cutt.ly",
              "shorturl.at", "rb.gy", "tiny.cc", "s.id", "lnkd.in", "t.ly", "v.gd", "bl.ink", "short.io", "qrco.de",
              "urlz.fr", "shorte.st", "adf.ly", "tr.im", "x.co", "trib.al", "dlvr.it", "surl.li", "u.to"}

ODD_TLDS = {"zip": "looks like a file name (.zip)", "mov": "looks like a file name (.mov)",
            "top": "", "xyz": "", "tk": "", "ml": "", "ga": "", "cf": "", "gq": "", "click": "", "link": "",
            "country": "", "kim": "", "work": "", "rest": "", "support": "", "icu": "", "buzz": "", "cyou": "",
            "monster": "", "sbs": "", "lol": "", "quest": "", "cam": "", "bar": "", "live": "", "online": "",
            "site": "", "website": "", "shop": "", "fit": "", "loan": "", "win": "", "bid": "", "gdn": ""}
DANGEROUS_EXT = {"exe", "scr", "pif", "com", "bat", "cmd", "vbs", "vbe", "js", "jse", "wsf", "hta", "msi", "msix",
                 "ps1", "lnk", "iso", "img", "vhd", "jar", "apk", "dll", "cpl", "reg", "appx", "dmg", "pkg"}
LURE_WORDS = ("login", "log-in", "signin", "sign-in", "verify", "verification", "secure", "account", "update",
              "confirm", "password", "passwd", "wallet", "unlock", "suspend", "billing", "invoice", "payment",
              "recover", "support", "authenticate", "webscr", "sso", "mfa", "2fa", "auth")
REDIRECT_PARAMS = {"url", "u", "next", "redirect", "redirect_uri", "redirect_url", "return", "returnto",
                   "return_url", "returnurl", "continue", "dest", "destination", "target", "goto", "link", "r",
                   "to", "out", "forward", "q", "uri", "redir", "service", "callback"}


# ======================================================================== defanging
def defang(url: str) -> str:
    """Make a URL safe to paste where it might become a link: ``hxxps://example[.]com/path``."""
    s = re.sub(r"^http", "hxxp", url.strip(), flags=re.I)
    s = re.sub(r"^ftp", "fxp", s, flags=re.I)
    if "://" not in s:                                     # javascript:, data: and the like
        return re.sub(r"^([a-z]+):", r"\1[:]", s, flags=re.I)
    m = re.match(r"([a-z][a-z0-9+.\-]*://)?([^/?#]*)(.*)", s, re.I | re.S)
    if not m:
        return s
    scheme, host, rest = m.group(1) or "", m.group(2), m.group(3)
    return scheme.replace("://", "[://]") + host.replace(".", "[.]") + rest


def refang(text: str) -> str:
    """Undo the usual ways of defanging: ``hxxp``, ``[.]``, ``(.)``, ``[dot]``, ``{.}``, ``[://]``,
    ``[:]``, ``[@]``, `` dot `` and friends. Works on a single URL or a whole text."""
    s = text
    s = re.sub(r"\bh(?:xx|\*\*|XX|xX|Xx)p(s?)\b", r"http\1", s)
    s = re.sub(r"\bfxp\b", "ftp", s, flags=re.I)
    s = re.sub(r"\[\s*:\s*/\s*/\s*\]|\[:\]//|\(:\)//", "://", s)
    s = re.sub(r"\[\s*:\s*\]|\(\s*:\s*\)", ":", s)
    s = re.sub(r"\[\s*(?:\.|dot)\s*\]|\(\s*(?:\.|dot)\s*\)|\{\s*(?:\.|dot)\s*\}|\s+dot\s+|\[dot\]", ".", s,
               flags=re.I)
    s = re.sub(r"\[\s*/\s*\]", "/", s)
    s = re.sub(r"\[at\]|\(at\)|\[@\]|\(@\)|\{@\}", "@", s, flags=re.I)
    return s


# Endings that are safe to treat as domain names in prose. Two-letter country endings that are
# also common file extensions (.py, .sh, .md, .rs, .pl...) are left out on purpose.
_TEXT_TLDS = ("com|net|org|edu|gov|mil|int|info|biz|io|co|me|us|uk|ca|au|de|fr|nl|it|es|ru|cn|jp|kr|in|br|mx|"
              "ch|se|no|fi|dk|be|at|pl|cz|ua|tr|ir|za|nz|ie|eu|asia|app|dev|xyz|top|online|site|shop|live|club|"
              "click|link|zip|mov|tk|ml|ga|cf|gq|icu|buzz|cyou|sbs|work|support|cloud|tech|store|ly|gd|to|ai|tv|cc")
_INDICATOR = re.compile(
    r"(?P<url>\b(?:https?|ftp)://[^\s\"'<>]+)"
    r"|(?P<email>\b[\w.+\-]+@(?:[a-z0-9\-]+\.)+[a-z]{2,24}\b)"
    r"|(?P<ip>\b(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}\b)"
    r"|(?P<domain>\b(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+(?:" + _TEXT_TLDS + r")\b(?![\w-]))",
    re.I)


def defang_text(text: str) -> str:
    """Defang everything in some text that could become a link: URLs, bare domains, IP addresses
    and email addresses (``evil[.]com``, ``203.0.113[.]9``, ``someone[@]evil[.]com``). The rest of
    the text is left as it is."""
    def one(m: re.Match) -> str:
        kind, value = m.lastgroup, m.group(0)
        if kind == "url":
            tail = re.search(r"[.,;:!?)\]'\"]+$", value)
            end = tail.group(0) if tail else ""
            return defang(value[: len(value) - len(end)]) + end
        if kind == "email":
            user, host = value.split("@", 1)
            return f"{user}[@]{host.replace('.', '[.]')}"
        if kind == "ip":
            head, last = value.rsplit(".", 1)
            return f"{head}[.]{last}"
        return value.replace(".", "[.]")
    return _INDICATOR.sub(one, text)


def extract_indicators(text: str) -> dict[str, list[str]]:
    """The URLs, domains, IP addresses and email addresses in some text (defanged ones too),
    refanged, each once: ``{"urls": [...], "domains": [...], "ips": [...], "emails": [...]}``.
    Domains and IPs that are part of a URL or an email address are listed too."""
    out: dict[str, list[str]] = {"urls": [], "domains": [], "ips": [], "emails": []}

    def put(kind: str, v: str) -> None:
        if v and v not in out[kind]:
            out[kind].append(v)
    for m in _INDICATOR.finditer(refang(text)):
        kind, value = m.lastgroup, m.group(0)
        if kind == "url":
            value = value.rstrip(".,;:!?)]'\"")
            put("urls", value)
            host = (urllib.parse.urlsplit(value).hostname or "")
            put("ips" if parse_ip(host) else "domains", host)
        elif kind == "email":
            put("emails", value)
            put("domains", value.split("@", 1)[1].lower())
        elif kind == "ip":
            put("ips", value)
        else:
            put("domains", value.lower())
    return out


# ======================================================================== IP addresses
def parse_ip(host: str) -> tuple[str, bool] | None:
    """An IP address in any of the forms browsers accept: ``(dotted form, was it disguised)``.

    Disguised forms include one big number (``3232235777``), hex (``0xC0A80101``), octal
    (``0300.0250.1.1``), and short forms (``127.1``). Returns None for anything else.
    """
    h = host.strip("[]")
    try:
        ip = ipaddress.ip_address(h)
        return str(ip), False
    except ValueError:
        pass
    parts = h.split(".")
    if not 1 <= len(parts) <= 4 or not all(parts):
        return None
    nums = []
    for p in parts:
        try:
            if p.lower().startswith("0x"):
                nums.append(int(p, 16))
            elif len(p) > 1 and p.startswith("0"):
                nums.append(int(p, 8))
            else:
                if not p.isdigit():
                    return None
                nums.append(int(p))
        except ValueError:
            return None
    last_room = 256 ** (5 - len(nums))
    if any(n > 255 for n in nums[:-1]) or nums[-1] >= last_room:
        return None
    value = 0
    for n in nums[:-1]:
        value = value * 256 + n
    value = value * last_room + nums[-1]
    if value >= 2 ** 32:
        return None
    dotted = str(ipaddress.IPv4Address(value))
    return dotted, dotted != h


# ======================================================================== lookalikes
_CONFUSABLE = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ј": "j", "ѕ": "s", "һ": "h",
    "ԁ": "d", "ɡ": "g", "ν": "v", "ο": "o", "α": "a", "ρ": "p", "ι": "i", "κ": "k", "τ": "t", "ԝ": "w", "ӏ": "l",
    "ı": "i", "ɩ": "i", "ℓ": "l", "ꞵ": "b", "ս": "u", "ց": "g", "օ": "o", "զ": "q", "Ꭵ": "i", "ꮃ": "w",
    "0": "o", "1": "l", "3": "e", "5": "s", "7": "t", "@": "a", "$": "s", "|": "l", "!": "i",
}


def skeleton(name: str) -> str:
    """What a name looks like, with look-alike letters folded together: ``pаypa1`` (with a Cyrillic
    а and a one) → ``paypal``. Accents are dropped, ``rn`` reads as ``m``, ``vv`` as ``w``."""
    s = unicodedata.normalize("NFKD", name.lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = "".join(_CONFUSABLE.get(ch, ch) for ch in s)
    s = s.replace("rn", "m").replace("vv", "w").replace("cl", "d").replace("ii", "u")
    return s


def _distance(a: str, b: str, limit: int = 3) -> int:
    """Edit distance, counting a swap of two neighbours as one edit (stops counting at ``limit``)."""
    if abs(len(a) - len(b)) >= limit:
        return limit
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return min(prev[-1], limit)


def _name_part(domain: str) -> str:
    _sub, reg, suffix = split_domain(domain)
    return reg[: -len(suffix) - 1] if suffix else reg


def lookalike(domain: str, targets: Iterable[str]) -> tuple[str, str] | None:
    """Which of ``targets`` (domains) ``domain`` imitates, and how - or None.

    It catches swapped look-alike letters (``paypa1``, a Cyrillic ``а``), one letter added,
    missing, changed or swapped (``gooogle``, ``micorsoft``), the same name under another ending
    (``paypal.co``), and the name with words added (``paypal-secure``).
    """
    reg = split_domain(domain)[1]
    name = _name_part(domain)
    skel = skeleton(name)
    for t in targets:
        t = t.lower().strip(".")
        if not t or reg == t or domain == t or domain.endswith("." + t):
            continue
        tname = _name_part(t)
        tskel = skeleton(tname)
        if len(tskel) < 4:
            continue
        if name == tname:
            return t, f"the same name as {t} under a different ending"
        if skel == tskel:
            return t, f"looks like {t} (look-alike characters)"
        if len(tskel) >= 6 and _distance(skel, tskel) == 1:
            return t, f"one letter away from {t}"
        parts = re.split(r"[-_.]", skel)
        if tskel in parts and len(parts) > 1:
            return t, f"has {tname} in it with other words added"
    return None


# ======================================================================== the assessment
@dataclass
class Sign:
    """One warning sign: what it is, how much it counts (points), and why."""
    id: str
    weight: int
    detail: str

    def __str__(self) -> str:
        return f"+{self.weight:<3} {self.detail}"


@dataclass
class Assessment:
    """Everything :func:`assess` found out about a URL."""
    input: str
    url: str                                   # refanged and with a scheme
    scheme: str = ""
    userinfo: str = ""
    host: str = ""                             # as it would be shown (Unicode)
    host_ascii: str = ""                       # as it's looked up (punycode)
    ip: str | None = None
    port: int | None = None
    path: str = ""
    query: list[tuple[str, str]] = field(default_factory=list)
    fragment: str = ""
    subdomain: str = ""
    domain: str = ""                           # the registered name: example.co.uk
    suffix: str = ""
    nested: list[str] = field(default_factory=list)    # URLs hidden in the query or path
    decoded: str = ""                          # with percent-encoding undone (all layers)
    signs: list[Sign] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        """0 to 100: the warning signs' points added up (capped)."""
        return min(100, sum(s.weight for s in self.signs))

    @property
    def verdict(self) -> str:
        """``"looks ordinary"``, ``"worth a closer look"`` or ``"suspicious"``."""
        return "suspicious" if self.score >= 50 else "worth a closer look" if self.score >= 20 else "looks ordinary"

    @property
    def defanged(self) -> str:
        return defang(self.url)

    def to_dict(self) -> dict[str, Any]:
        return {"input": self.input, "url": self.url, "defanged": self.defanged, "score": self.score,
                "verdict": self.verdict, "scheme": self.scheme, "userinfo": self.userinfo or None, "host": self.host,
                "host_ascii": self.host_ascii, "ip": self.ip, "port": self.port, "domain": self.domain,
                "subdomain": self.subdomain or None, "suffix": self.suffix, "path": self.path,
                "query": [list(p) for p in self.query], "fragment": self.fragment or None, "nested": self.nested,
                "signs": [{"id": s.id, "weight": s.weight, "detail": s.detail} for s in self.signs],
                "notes": self.notes}

    def text(self) -> str:
        """A plain-text report."""
        rows = [("URL", self.defanged), ("Verdict", f"{self.verdict} ({self.score}/100)"), ("Scheme", self.scheme),
                ("Host", self.host + (f"  (looked up as {self.host_ascii})" if self.host_ascii != self.host else "")),
                ("Domain", self.domain), ("Subdomain", self.subdomain), ("IP", self.ip or ""),
                ("Port", str(self.port or "")), ("User info", self.userinfo), ("Path", self.path),
                ("Fragment", self.fragment)]
        out = [f"{k:<10} {v}" for k, v in rows if v]
        for k, v in self.query:
            out.append(f"{'Query':<10} {k} = {v}")
        for n in self.nested:
            out.append(f"{'Hidden URL':<10} {defang(n)}")
        if self.signs:
            out += ["", "Warning signs:"] + [f"  {s}" for s in self.signs]
        if self.notes:
            out += ["", "Notes:"] + [f"  {n}" for n in self.notes]
        return "\n".join(out)


_LOCAL_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
                                                 "fc00::/7")]
_DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")]


def _ip_note(ip: str) -> str | None:
    """What kind of address this is, when it isn't an ordinary public one."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if a.is_loopback:
        return f"{ip} is this computer itself"
    if any(a in n for n in _LOCAL_NETS):
        return f"{ip} is a private address: it can only be reached from inside a network"
    if a.is_link_local:
        return f"{ip} is a link-local address: only reachable on the same network segment"
    if any(a in n for n in _DOC_NETS):
        return f"{ip} is reserved for documentation and examples: nothing real lives there"
    if a.is_multicast or a.is_reserved or a.is_unspecified:
        return f"{ip} is a special-purpose address, not a website"
    return None


def _unquote_layers(s: str, limit: int = 5) -> tuple[str, int]:
    n = 0
    while n < limit and re.search(r"%[0-9a-fA-F]{2}", s):
        new = urllib.parse.unquote(s)
        if new == s:
            break
        s, n = new, n + 1
    return s, n


def _randomness(label: str) -> float:
    """How random a name looks, 0 to about 1: long, high-entropy, few vowels, digits mixed in."""
    if len(label) < 8:
        return 0.0
    counts = Counter(label)
    ent = -sum(c / len(label) * math.log2(c / len(label)) for c in counts.values())
    vowels = sum(label.count(v) for v in "aeiou") / len(label)
    digits = sum(ch.isdigit() for ch in label) / len(label)
    run = max((len(m) for m in re.findall(r"[bcdfghjklmnpqrstvwxz]+", label)), default=0)
    score = (ent - 3.0) / 1.5 + (0.25 - vowels) * 2 + (0.3 if 0.15 < digits < 0.7 else 0) + (0.3 if run >= 5 else 0)
    return max(0.0, round(score, 2))


def _scripts(label: str) -> set[str]:
    out = set()
    for ch in label:
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            out.add(name.split(" ")[0] if name else "UNKNOWN")
    return out


def _nested(value: str) -> list[str]:
    found = []
    v, _ = _unquote_layers(value)
    for m in re.finditer(r"(?:https?|ftp)://[^\s\"'<>]+", v, re.I):
        found.append(m.group(0))
    if not found and re.fullmatch(r"[A-Za-z0-9+/_\-]{16,}={0,2}", v):
        try:
            raw = base64.b64decode(v.replace("-", "+").replace("_", "/") + "=" * (-len(v) % 4)).decode("utf-8")
            found += re.findall(r"(?:https?|ftp)://[^\s\"'<>]+", raw, re.I)
        except (ValueError, UnicodeDecodeError):
            pass
    return found


def assess(text: str, own: Sequence[str] = (), well_known: Sequence[str] | None = None) -> Assessment:
    """Look a URL over, offline.

    :param text: the URL (defanged ones are fine, as are ones without ``http://``)
    :param own: your own domains: lookalikes of these count the most
    :param well_known: domains often imitated (default :data:`WELL_KNOWN`)
    :raises UrlError: for empty input or text that isn't a URL at all
    """
    raw = text.strip()
    if not raw:
        raise UrlError("there's no URL")
    url = refang(raw)
    a = Assessment(raw, url)
    add = a.signs.append
    if url != raw:
        a.notes.append("it was defanged; this is the real address")
    low = url.lower()
    if low.startswith(("javascript:", "data:", "vbscript:", "file:")):
        scheme = low.split(":", 1)[0]
        a.scheme = scheme
        add(Sign("script_scheme", 60, f"a {scheme}: address runs or shows content directly instead of opening a site"))
        if scheme == "data" and re.search(r"text/html|base64", low):
            add(Sign("data_html", 20, "a data: address carrying a whole page: a common way to fake a sign-in page"))
        return a
    if not re.match(r"[a-z][a-z0-9+.\-]*://", url, re.I):
        if re.match(r"[a-z][a-z0-9+.\-]*:", url, re.I) and not re.match(r"[^:/]+:\d", url):
            raise UrlError(f"{raw!r} isn't a web address", hint="give something like https://example.com/page")
        url = "http://" + url
        a.url = url
        a.notes.append("no scheme was given; http:// was assumed")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError as e:
        raise UrlError(f"{raw!r} can't be read as a URL: {e}") from e
    a.scheme = parts.scheme.lower()
    netloc = parts.netloc
    if "@" in netloc:
        a.userinfo = netloc.rsplit("@", 1)[0]
    host = (parts.hostname or "").rstrip(".")
    host_unq, layers = _unquote_layers(host)
    if layers:
        add(Sign("encoded_host", 25, "the host name is percent-encoded, which hides what it really is"))
        host = host_unq.lower()
    if not host:
        raise UrlError(f"{raw!r} has no host name")
    a.port = port
    a.path = parts.path
    a.query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    a.fragment = parts.fragment
    a.decoded, path_layers = _unquote_layers(parts.path + ("?" + parts.query if parts.query else ""))
    # ---- the host: an IP, or a name (Unicode and punycode)
    ip = parse_ip(host)
    if ip:
        a.ip, disguised = ip
        a.host = a.host_ascii = host
        add(Sign("ip_host", 25, f"the host is an IP address ({a.ip}) rather than a name"))
        if disguised:
            add(Sign("disguised_ip", 25, f"the IP address is written in a disguised form ({host} is {a.ip})"))
        note = _ip_note(a.ip)
        if note:
            a.notes.append(note)
    else:
        try:
            ascii_host = host.encode("idna").decode("ascii") if not host.isascii() else host
        except UnicodeError:
            ascii_host = host
        try:
            uni = ".".join(lab[4:].encode("ascii").decode("punycode") if lab.startswith("xn--") else lab
                           for lab in ascii_host.split("."))
        except UnicodeError:
            uni = host
        a.host, a.host_ascii = uni, ascii_host
        a.subdomain, a.domain, a.suffix = split_domain(ascii_host)
        if a.host != a.host_ascii:
            add(Sign("unicode_host", 20, f"the name has non-English letters: it's shown as {a.host} but is really "
                                          f"{a.host_ascii}"))
            for lab in a.host.split("."):
                scripts = _scripts(lab)
                if len(scripts) > 1:
                    add(Sign("mixed_scripts", 30, f"{lab!r} mixes alphabets ({', '.join(sorted(scripts)).lower()}): "
                                                   "a classic way to fake a familiar name"))
                    break
        found = lookalike(a.host, own) if own else None
        if found:
            add(Sign("lookalike_own", 45, f"it imitates your domain: {found[1]}"))
        else:
            found = lookalike(a.host, WELL_KNOWN if well_known is None else well_known)
            if found:
                add(Sign("lookalike", 35, f"it imitates a well-known site: {found[1]}"))
        brands = [t for t in list(own) + list(WELL_KNOWN if well_known is None else well_known)
                  if _name_part(t) and len(_name_part(t)) >= 5]
        sub_words = {skeleton(w) for w in re.split(r"[.\-_]", a.subdomain) if w}
        for t in brands:
            tname = _name_part(t)
            if a.subdomain and skeleton(tname) in sub_words and a.domain != t:
                add(Sign("brand_in_subdomain", 30, f"{tname} appears before the real domain ({a.domain}): "
                                                   f"{a.host} belongs to {a.domain}, not {t}"))
                break
        labels = a.subdomain.split(".") if a.subdomain else []
        if len(labels) >= 4:
            add(Sign("many_subdomains", 10, f"{len(labels)} levels of subdomain push the real domain out of view"))
        tld = a.suffix.rsplit(".", 1)[-1]
        if tld in ODD_TLDS:
            add(Sign("odd_tld", 10 if ODD_TLDS[tld] else 5,
                     f".{tld} {ODD_TLDS[tld]}" if ODD_TLDS[tld] else f".{tld} names are cheap and often misused"))
        if a.suffix in FREE_HOSTING or a.domain in FREE_HOSTING:
            add(Sign("free_hosting", 10, f"{a.suffix} gives anyone a name quickly and for free"))
        name = _name_part(a.host)
        rand = max([_randomness(name)] + [_randomness(x) for x in labels])
        if rand >= 0.6:
            add(Sign("random_name", 10, "part of the name looks randomly generated"))
        if name.count("-") >= 3:
            add(Sign("hyphens", 5, f"{name.count('-')} hyphens in the name"))
        if a.domain in SHORTENERS or a.host_ascii in SHORTENERS:
            add(Sign("shortener", 10, f"{a.domain} is a link shortener: the real destination is hidden"))
    # ---- the rest of the address
    if a.userinfo:
        add(Sign("userinfo", 35, f"everything before '@' ({a.userinfo!r}) is ignored by browsers: "
                                 f"this really goes to {a.host}"))
        named = [t for t in list(own) + list(WELL_KNOWN if well_known is None else well_known)
                 if _name_part(t) and skeleton(_name_part(t)) in {skeleton(w) for w in re.split(r"[.@:\-]", a.userinfo)}]
        if named:
            add(Sign("userinfo_brand", 15, f"the ignored part names {named[0]} to make you think that's where it goes"))
    if port is not None and port not in (80, 443, 8080, 8443):
        add(Sign("odd_port", 10, f"it uses port {port}, not the usual web ports"))
    if a.scheme == "http":
        add(Sign("not_https", 5, "it's not encrypted (http, not https)"))
    if len(url) > 200:
        add(Sign("long_url", 10, f"it's very long ({len(url)} characters), which hides the important part"))
    elif len(url) > 100:
        add(Sign("long_url", 5, f"it's long ({len(url)} characters)"))
    if path_layers >= 2:
        add(Sign("layered_encoding", 10, f"the path or query is percent-encoded {path_layers} times over"))
    last = a.path.rsplit("/", 1)[-1].lower()
    exts = last.split(".")[1:]
    if len(exts) >= 2 and exts[-1] in DANGEROUS_EXT and exts[-2].isalpha() and len(exts[-2]) <= 4:
        add(Sign("double_extension", 25, f"{last!r} has two extensions: it looks like .{exts[-2]} "
                                         f"but is really .{exts[-1]}"))
    elif exts and exts[-1] in DANGEROUS_EXT:
        add(Sign("program_download", 15, f"it downloads a .{exts[-1]} file, which can run programs"))
    for k, v in a.query:
        for n in _nested(v):
            if n not in a.nested:
                a.nested.append(n)
        if k.lower() in REDIRECT_PARAMS and _nested(v):
            add(Sign("redirect", 10, f"the {k!r} parameter sends you on to another address"))
            break
    for n in _nested(a.path):
        if n not in a.nested:
            a.nested.append(n)
    lure_text = (a.subdomain + " " + a.decoded).lower()
    lures = sorted({w for w in LURE_WORDS if re.search(rf"(^|[^a-z]){re.escape(w)}([^a-z]|$)", lure_text)})
    if lures and any(s.id in ("lookalike", "lookalike_own", "brand_in_subdomain", "ip_host", "free_hosting",
                              "odd_tld", "unicode_host") for s in a.signs):
        add(Sign("lure_words", 10, f"sign-in or payment words ({', '.join(lures[:4])}) on a site that isn't "
                                   "what it seems"))
    elif lures:
        a.notes.append(f"it has sign-in or payment words ({', '.join(lures[:4])}): fine on the real site, a lure "
                       "elsewhere")
    return a


def assess_many(urls: Iterable[str], own: Sequence[str] = ()) -> list[Assessment]:
    """Assess several; ones that can't be read are left out (see :func:`extract_urls` to find them in text)."""
    out = []
    seen = set()
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        try:
            out.append(assess(u, own))
        except UrlError:
            continue
    return out


_URL_CHAR = r"(?:\[\.\]|\[dot\]|\(\.\)|\{\.\}|\[:\]|[^\s\"'<>\[\]\(\)\{\}])"
_URL_IN_TEXT = re.compile(
    r"(?:h(?:tt|xx|\*\*)ps?|fxp|ftp)(?:\[:\]|:)(?://|\[://\])" + _URL_CHAR + "+"
    r"|(?:h(?:tt|xx)ps?)\[://\]" + _URL_CHAR + "+"
    r"|\b(?:[a-z0-9\-]+(?:\[\.\]|\(\.\)|\.))+(?:com|net|org|io|co|info|biz|top|xyz|ru|cn|uk|de|app|dev|zip|mov)"
    r"\b(?:/[^\s\"'<>]*)?", re.I)


def extract_urls(text: str) -> list[str]:
    """URLs found in any text: emails, logs, chat, a list (defanged ones too), in order, once each."""
    found: list[str] = []
    for m in _URL_IN_TEXT.finditer(text):
        u = m.group(0).rstrip(".,;:!?)'\"")
        if u not in found:
            found.append(u)
    return found


# ======================================================================== reports
_COLUMNS = ["score", "verdict", "defanged", "domain", "ip", "signs"]


def _row(a: Assessment) -> dict[str, Any]:
    return {"score": a.score, "verdict": a.verdict, "defanged": a.defanged, "domain": a.domain or a.ip or "",
            "ip": a.ip or "", "signs": "; ".join(s.detail for s in sorted(a.signs, key=lambda s: -s.weight))}


def report_csv(items: Sequence[Assessment]) -> str:
    """A CSV table, worst first."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, _COLUMNS, lineterminator="\n")
    w.writeheader()
    for a in sorted(items, key=lambda a: -a.score):
        w.writerow(_row(a))
    return buf.getvalue()


def report_json(items: Sequence[Assessment]) -> str:
    """Everything, as JSON, worst first."""
    return json.dumps([a.to_dict() for a in sorted(items, key=lambda a: -a.score)], indent=2, ensure_ascii=False)


def report_markdown(items: Sequence[Assessment], title: str = "URL assessment") -> str:
    """A Markdown report: a summary table, then each URL that has warning signs. URLs are defanged."""
    items = sorted(items, key=lambda a: -a.score)
    counts = Counter(a.verdict for a in items)
    out = [f"# {title}", "",
           f"{len(items)} URLs: {counts.get('suspicious', 0)} suspicious, "
           f"{counts.get('worth a closer look', 0)} worth a closer look, {counts.get('looks ordinary', 0)} ordinary.",
           "", "All URLs are defanged. Checked offline: nothing was visited or looked up.", "",
           "| Score | Verdict | URL | Main reason |", "|---:|---|---|---|"]
    for a in items:
        top = max(a.signs, key=lambda s: s.weight).detail if a.signs else ""
        out.append(f"| {a.score} | {a.verdict} | `{a.defanged}` | {top.replace('|', '/')} |")
    for a in items:
        if not a.signs:
            continue
        out += ["", f"## `{a.defanged}`", "", f"**{a.verdict}** ({a.score}/100)", ""]
        out += [f"- +{s.weight}: {s.detail}" for s in sorted(a.signs, key=lambda s: -s.weight)]
        if a.nested:
            out += ["", "Hidden addresses: " + ", ".join(f"`{defang(n)}`" for n in a.nested)]
    return "\n".join(out) + "\n"
