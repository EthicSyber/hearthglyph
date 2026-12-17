"""Email headers read for people: the route a message took (each hop, how long it waited, whether
it was encrypted), what the receiving servers concluded about SPF, DKIM and DMARC, who it claims
to be from and who it really came from, and the warning signs, weighed and explained. Offline;
:func:`network_findings` checks the sender's DNS only when asked.

::

    a = analyse(open("suspicious.eml").read(), own=["example.com"])
    a.verdict, a.score          # 'suspicious', 85
    for s in a.signs: print(s)  # +35 the name shown, "PayPal", isn't who sent it ...
    for hop in a.hops: print(hop.by_host, hop.delay)

Paste just the headers or give a whole message (``.eml``): with a body, its links and attachments
are looked at too.
"""
from __future__ import annotations

import email
import email.policy
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Callable, Sequence

from ..errors import HearthValueError
from .mailauth import Finding, parse_dkim, parse_tags
from .suffixes import split_domain
from .url import DANGEROUS_EXT, WELL_KNOWN, Sign, assess, extract_urls, lookalike

__all__ = ["HeaderError", "Hop", "AuthResult", "Analysis", "analyse", "parse_received", "parse_auth_results",
           "network_findings", "FREE_MAIL", "LURE_SUBJECT"]

#: Free mail providers: a business writing from one of these is worth a second look.
FREE_MAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
             "ymail.com", "aol.com", "icloud.com", "me.com", "mail.com", "gmx.com", "gmx.net", "gmx.de",
             "proton.me", "protonmail.com", "zoho.com", "yandex.com", "yandex.ru", "mail.ru", "qq.com", "163.com",
             "web.de", "tutanota.com", "fastmail.com"}
#: Words that push you to act fast, in a subject.
LURE_SUBJECT = ("urgent", "immediately", "action required", "verify", "suspended", "suspend", "locked", "unusual",
                "invoice", "payment", "overdue", "password", "expire", "expires", "confirm", "security alert",
                "final notice", "refund", "wire", "gift card", "docusign", "shared a document", "voicemail")
MACRO_EXT = {"docm", "xlsm", "pptm", "dotm", "xlam", "xltm"}


class HeaderError(HearthValueError):
    """Text that isn't an email's headers."""


# ---------------------------------------------------------------- the route
@dataclass
class Hop:
    """One server handing the message on: ``from_host`` (what the sender called itself),
    ``from_rdns`` and ``from_ip`` (who it really was, as the receiver saw), ``by_host`` (the
    receiver), ``protocol`` (``ESMTPS`` and the like), and when. ``delay`` is the seconds since the
    hop before (None for the first, or when a date is missing)."""
    from_host: str = ""
    from_rdns: str = ""
    from_ip: str = ""
    by_host: str = ""
    protocol: str = ""
    id: str = ""
    recipient: str = ""
    date: datetime | None = None
    tls: bool = False
    delay: float | None = None
    raw: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"from": self.from_host, "from_rdns": self.from_rdns, "from_ip": self.from_ip, "by": self.by_host,
                "with": self.protocol, "id": self.id, "for": self.recipient,
                "date": self.date.isoformat() if self.date else None, "tls": self.tls, "delay": self.delay}


_IP = r"(?:\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:.]+)"


def _unfold(v: str) -> str:
    return re.sub(r"\s+", " ", v).strip()


def parse_received(value: str) -> Hop:
    """Read one ``Received:`` header."""
    v = _unfold(value)
    head, _, when = v.rpartition(";")
    if not _:
        head, when = v, ""
    hop = Hop(raw=v)
    m = re.search(r"\bfrom\s+(\S+)(?:\s+\(([^()]*(?:\([^()]*\)[^()]*)*)\))?", head, re.I)
    if m:
        hop.from_host = m.group(1).strip("[]")
        detail = m.group(2) or ""
        ip = re.search(r"\[(?:IPv6:)?(" + _IP + r")\]", detail) or re.search(r"(?<![\w.:])(" + _IP + r")(?![\w.:])",
                                                                             detail)
        if ip:
            hop.from_ip = ip.group(1)
        rdns = re.match(r"\s*([A-Za-z0-9][\w.-]*\.[A-Za-z]{2,})\b", detail)
        if rdns:
            hop.from_rdns = rdns.group(1).lower()
        if not hop.from_ip and re.fullmatch(_IP, hop.from_host):
            hop.from_ip = hop.from_host
    m = re.search(r"\bby\s+(\S+)", head, re.I)
    if m:
        hop.by_host = m.group(1).strip("[]();")
    m = re.search(r"\bwith\s+(?:Microsoft\s+)?([A-Za-z0-9_-]+)", head, re.I)
    if m:
        hop.protocol = m.group(1)
    m = re.search(r"\bid\s+<?([^\s;>]+)", head, re.I)
    if m:
        hop.id = m.group(1)
    m = re.search(r"\bfor\s+<?([^\s;>]+@[^\s;>]+)", head, re.I)
    if m:
        hop.recipient = m.group(1)
    hop.tls = bool(re.search(r"\b(ESMTPS|ESMTPSA|LMTPS|SMTPS|UTF8SMTPS)\b|\bversion=TLS|\bTLS1_?[23]|\bcipher=", v, re.I))
    try:
        hop.date = parsedate_to_datetime(when.strip()) if when.strip() else None
        if hop.date is not None and hop.date.tzinfo is None:
            hop.date = hop.date.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        hop.date = None
    return hop


# --------------------------------------------------- authentication results
@dataclass
class AuthResult:
    """One verdict in an ``Authentication-Results`` header: ``method`` (spf, dkim, dmarc, arc...),
    ``result`` (pass, fail, softfail, none...), its ``props`` (``smtp.mailfrom``, ``header.d``...),
    and the ``server`` that reached it."""
    server: str
    method: str
    result: str
    props: dict[str, str] = field(default_factory=dict)
    comment: str = ""

    def __str__(self) -> str:
        extra = " ".join(f"{k}={v}" for k, v in self.props.items())
        return f"{self.method}={self.result}" + (f" {extra}" if extra else "")


def _split_outside_parens(text: str, sep: str = ";") -> list[str]:
    out, depth, cur, quote = [], 0, [], False
    for ch in text:
        if ch == '"':
            quote = not quote
        elif not quote and ch == "(":
            depth += 1
        elif not quote and ch == ")":
            depth = max(0, depth - 1)
        if ch == sep and depth == 0 and not quote:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def parse_auth_results(value: str) -> list[AuthResult]:
    """Read an ``Authentication-Results`` (or ``ARC-Authentication-Results``) header."""
    parts = _split_outside_parens(_unfold(value))
    if parts and re.fullmatch(r"\s*i=\d+\s*", parts[0]):              # ARC: i=1; server; results
        parts = parts[1:]
    if parts and re.match(r"\s*[\w-]+\s*=", re.sub(r"\([^()]*\)", "", parts[0])):
        server, results = "", parts                               # no server named (Microsoft leaves it out)
    else:
        server, results = (parts[0].split()[0] if parts and parts[0].split() else ""), parts[1:]
    out = []
    for part in results:
        comments = " ".join(re.findall(r"\(([^()]*)\)", part))
        bare = re.sub(r"\([^()]*\)", " ", part).strip()
        m = re.match(r"([\w-]+)\s*=\s*([\w-]+)(.*)", bare)
        if not m:
            continue
        props = dict(re.findall(r"([\w-]+\.[\w-]+)\s*=\s*(\"[^\"]*\"|[^\s;]+)", m.group(3)))
        props = {k: v.strip('"') for k, v in props.items()}
        out.append(AuthResult(server, m.group(1).lower(), m.group(2).lower(), props, comments.strip()))
    return out


# ------------------------------------------------------------- the message
class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.links.append((self._href, re.sub(r"\s+", " ", "".join(self._text)).strip()))
            self._href = None


@dataclass
class Analysis:
    """Everything :func:`analyse` found. ``headers`` are every header, decoded, in order;
    ``hops`` the route, oldest first; ``auth`` the verdicts of the top ``Authentication-Results``
    (``all_auth`` from every one); ``signs`` the warning signs, scored into ``score`` (0-100)."""
    headers: list[tuple[str, str]] = field(default_factory=list)
    subject: str = ""
    from_name: str = ""
    from_addr: str = ""
    reply_to: list[str] = field(default_factory=list)
    return_path: str = ""
    sender: str = ""
    to: list[str] = field(default_factory=list)
    date: datetime | None = None
    message_id: str = ""
    mailer: str = ""
    hops: list[Hop] = field(default_factory=list)
    auth: list[AuthResult] = field(default_factory=list)
    all_auth: list[AuthResult] = field(default_factory=list)
    received_spf: str = ""
    dkim_signatures: list[dict[str, str]] = field(default_factory=list)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)
    signs: list[Sign] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    has_body: bool = False

    @property
    def from_domain(self) -> str:
        return self.from_addr.rpartition("@")[2].lower().rstrip(".")

    @property
    def score(self) -> int:
        return min(100, sum(s.weight for s in self.signs))

    @property
    def verdict(self) -> str:
        return "suspicious" if self.score >= 50 else "worth a closer look" if self.score >= 20 else "looks ordinary"

    def result(self, method: str) -> AuthResult | None:
        """The receiving server's verdict for ``spf``, ``dkim``, ``dmarc``... (a pass if any passed)."""
        got = [r for r in self.auth if r.method == method]
        return next((r for r in got if r.result == "pass"), got[0] if got else None)

    @property
    def total_delay(self) -> float | None:
        dates = [h.date for h in self.hops if h.date]
        return (dates[-1] - dates[0]).total_seconds() if len(dates) > 1 else None

    def text(self) -> str:
        lines = [f"{self.verdict.upper()}  {self.score}/100", ""]
        for k, v in (("From", f"{self.from_name} <{self.from_addr}>" if self.from_name else self.from_addr),
                     ("Reply-To", ", ".join(self.reply_to)), ("Return-Path", self.return_path),
                     ("Subject", self.subject), ("Date", self.date.isoformat() if self.date else ""),
                     ("Message-ID", self.message_id), ("Sent with", self.mailer)):
            if v:
                lines.append(f"{k:<12}{v}")
        if self.auth:
            lines += ["", "Checks (by " + (self.auth[0].server or "the receiver") + ")"]
            lines += [f"  {r}" for r in self.auth]
        if self.hops:
            lines += ["", f"Route ({len(self.hops)} hops)"]
            for i, h in enumerate(self.hops, 1):
                came = h.from_rdns or h.from_host or "(inside the receiver)"
                ip = f" [{h.from_ip}]" if h.from_ip and h.from_ip != came else ""
                delay = f"  +{_duration(h.delay)}" if h.delay is not None else ""
                lines.append(f"  {i}. {came}{ip} → {h.by_host} {h.protocol}{' TLS' if h.tls else ''}{delay}")
        if self.attachments:
            lines += ["", "Attachments"] + [f"  {a['name']} ({a['type']}, {a['size']:,} bytes)" for a in self.attachments]
        if self.signs:
            lines += ["", "Warning signs"] + [f"  {s}" for s in sorted(self.signs, key=lambda s: -s.weight)]
        else:
            lines += ["", "Nothing stands out."]
        lines += [f"· {n}" for n in self.notes]
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "score": self.score, "subject": self.subject, "from_name": self.from_name,
                "from": self.from_addr, "reply_to": self.reply_to, "return_path": self.return_path,
                "date": self.date.isoformat() if self.date else None, "message_id": self.message_id,
                "mailer": self.mailer, "hops": [h.to_dict() for h in self.hops],
                "auth": [{"server": r.server, "method": r.method, "result": r.result, "props": r.props}
                         for r in self.auth],
                "dkim_signatures": self.dkim_signatures, "attachments": self.attachments,
                "links": [{"url": u, "text": t} for u, t in self.links],
                "signs": [{"id": s.id, "weight": s.weight, "detail": s.detail} for s in self.signs],
                "notes": self.notes}


def _duration(s: float | None) -> str:
    if s is None:
        return ""
    sign = "-" if s < 0 else ""
    s = abs(s)
    if s < 60:
        return f"{sign}{s:.0f}s"
    if s < 3600:
        return f"{sign}{s / 60:.0f}m"
    if s < 86400:
        return f"{sign}{s / 3600:.1f}h"
    return f"{sign}{s / 86400:.1f}d"


def _decode(value: Any) -> str:
    try:
        return _unfold(str(make_header(decode_header(str(value)))))
    except (UnicodeError, LookupError, ValueError, email.errors.HeaderParseError):
        return _unfold(str(value))


def _org(domain: str) -> str:
    return split_domain(domain.lower().rstrip("."))[1] if domain else ""


def _domain_of(addr: str) -> str:
    return parseaddr(addr)[1].rpartition("@")[2].lower().rstrip(">.")


def analyse(text: str | bytes, own: Sequence[str] = (), now: datetime | None = None) -> Analysis:
    """Read an email's headers (or a whole message) and weigh what they show.

    :param own: your own domains: a sender imitating one of these counts the most
    :param now: what time it is (to spot dates in the future; tests pass their own)
    :raises HeaderError: there are no headers in it
    """
    if isinstance(text, bytes):
        msg = email.message_from_bytes(text, policy=email.policy.compat32)
    else:
        text = text.lstrip("\ufeff").replace("\r\n", "\n")
        text = re.sub(r"^\s*\n", "", text)
        msg = email.message_from_string(text, policy=email.policy.compat32)
    if not msg.keys():
        raise HeaderError("there are no email headers in that",
                          hint="paste the message's headers (in most mail apps: Show original, or View source)")
    a = Analysis()
    a.headers = [(k, _decode(v)) for k, v in msg.items()]
    get = lambda name: _decode(msg.get(name, "")) if msg.get(name) is not None else ""   # noqa: E731
    a.subject = get("Subject")
    raw_from = get("From")
    a.from_name, a.from_addr = parseaddr(raw_from)
    a.from_addr = a.from_addr.strip()
    a.reply_to = [addr for _n, addr in getaddresses(msg.get_all("Reply-To") or []) if addr]
    a.return_path = parseaddr(get("Return-Path"))[1]
    a.sender = parseaddr(get("Sender"))[1]
    a.to = [addr for _n, addr in getaddresses((msg.get_all("To") or []) + (msg.get_all("Cc") or [])) if addr]
    a.message_id = get("Message-ID").strip("<> ")
    a.mailer = get("X-Mailer") or get("User-Agent")
    try:
        a.date = parsedate_to_datetime(get("Date")) if get("Date") else None
        if a.date is not None and a.date.tzinfo is None:
            a.date = a.date.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        a.notes.append("its Date header can't be read")
    a.hops = [parse_received(str(v)) for v in reversed(msg.get_all("Received") or [])]
    last = None
    for h in a.hops:
        if h.date and last:
            h.delay = (h.date - last).total_seconds()
        if h.date:
            last = h.date
    auth_headers = msg.get_all("Authentication-Results") or []
    if auth_headers:
        a.auth = parse_auth_results(str(auth_headers[0]))       # the top one: added by your own mail server
        a.all_auth = [r for v in auth_headers for r in parse_auth_results(str(v))]
    a.received_spf = _decode(msg.get("Received-SPF", "")) if msg.get("Received-SPF") else ""
    for sig in msg.get_all("DKIM-Signature") or []:
        tags, _ = parse_tags(_unfold(str(sig)))
        a.dkim_signatures.append({k: tags.get(k, "") for k in ("d", "s", "a", "i", "h", "l", "t", "x") if k in tags})
    # the body, if there is one
    if msg.is_multipart() or (msg.get_payload() and str(msg.get_payload()).strip()):
        a.has_body = True
        for part in msg.walk():
            if part.is_multipart():
                continue
            name = part.get_filename()
            ctype = part.get_content_type()
            if name or part.get_content_disposition() == "attachment":
                payload = part.get_payload(decode=True) or b""
                a.attachments.append({"name": _decode(name or "(no name)"), "type": ctype, "size": len(payload)})
                continue
            if ctype in ("text/plain", "text/html"):
                body = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                try:
                    content = body.decode(charset, "replace")
                except LookupError:
                    content = body.decode("utf-8", "replace")
                if ctype == "text/html":
                    p = _Links()
                    try:
                        p.feed(content)
                    except Exception:                             # noqa: BLE001 - broken HTML is common
                        pass
                    a.links += [(h, t) for h, t in p.links if h and re.match(r"(?i)https?://", h)]
                else:
                    a.links += [(u, "") for u in extract_urls(content)]
        seen: set[str] = set()
        a.links = [(u, t) for u, t in a.links if not (u in seen or seen.add(u))]
    _weigh(a, own, now or datetime.now(timezone.utc))
    return a


def _weigh(a: Analysis, own: Sequence[str], now: datetime) -> None:
    add = a.signs.append
    dom = a.from_domain
    org = _org(dom)
    name = a.from_name.strip()
    # the name shown
    shown = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", name)
    if shown and shown.group().lower() != a.from_addr.lower():
        add(Sign("display_address", 35, f"the name shown has an address in it, {shown.group()}, but it was sent "
                                        f"from {a.from_addr}"))
    brands = {split_domain(w)[1].split(".")[0]: w for w in list(WELL_KNOWN) + list(own)}
    for word in re.findall(r"[a-z0-9]+", name.lower()):
        target = brands.get(word)
        if target and len(word) >= 4 and _org(target) != org and not org.startswith(word + "."):
            add(Sign("display_brand", 25, f"the name shown says {word!r}, but it came from {dom or 'nowhere'}, which "
                                          f"isn't {target}"))
            break
    if dom:
        found = lookalike(dom, list(own) + WELL_KNOWN)
        if found:
            heavy = found[0] in own
            add(Sign("lookalike_sender", 45 if heavy else 40, f"the sender's domain {dom} {found[1]}"))
        if dom.startswith("xn--") or ".xn--" in dom or not dom.isascii():
            add(Sign("unicode_sender", 15, f"the sender's domain {dom} is written in non-Latin letters (punycode), "
                                           "which can imitate familiar names"))
        if org in FREE_MAIL and name and any(w in name.lower() for w in ("support", "billing", "security",
                                                                          "service", "team", "account", "bank")):
            add(Sign("free_mail_business", 15, f"it sounds official ({name!r}) but comes from a free {org} address"))
    elif a.from_addr == "":
        add(Sign("no_sender", 20, "it has no From address"))
    # where replies go, and where bounces go
    for r in a.reply_to:
        rdom = _org(r.rpartition("@")[2])
        if rdom and rdom != org:
            free = " (a free mail address)" if rdom in FREE_MAIL else ""
            add(Sign("reply_elsewhere", 25 if free else 15, f"replies go to {r}{free}, not to {dom}"))
            break
    if a.return_path and org and _org(a.return_path.rpartition("@")[2]) not in (org, ""):
        a.notes.append(f"bounces go to {a.return_path.rpartition('@')[2]}: normal for mail sent through a mailing "
                       "service, a sign of spoofing if the checks below fail")
    # the receiving server's checks
    spf, dkim, dmarc = a.result("spf"), a.result("dkim"), a.result("dmarc")
    if a.auth:
        if dmarc and dmarc.result in ("fail", "permerror"):
            add(Sign("dmarc_fail", 35, f"DMARC failed: the receiving server couldn't tie it to {dom}"))
        if spf and spf.result in ("fail", "permerror"):
            add(Sign("spf_fail", 25, "SPF failed: it came from a server its domain doesn't allow"))
        elif spf and spf.result == "softfail":
            add(Sign("spf_softfail", 10, "SPF soft-failed: probably not from a server its domain uses"))
        if dkim and dkim.result in ("fail", "permerror"):
            add(Sign("dkim_fail", 20, "DKIM failed: the signature doesn't match, so it was changed or forged"))
        elif dkim is None or dkim.result == "none":
            add(Sign("dkim_none", 10, "it isn't DKIM-signed"))
        if dmarc is None and spf and spf.result != "pass" and (dkim is None or dkim.result != "pass"):
            add(Sign("unauthenticated", 15, "nothing proves it came from its sender: no SPF or DKIM pass"))
    elif a.hops:
        a.notes.append("no Authentication-Results header: the receiving server's checks aren't in what was pasted")
    aligned = [s for s in a.dkim_signatures if s.get("d") and org and _org(s["d"]) == org]
    if a.dkim_signatures and not aligned and dom and not (dmarc and dmarc.result == "pass"):
        others = ", ".join(sorted({s.get("d", "?") for s in a.dkim_signatures}))
        add(Sign("dkim_unaligned", 10, f"it's signed by {others}, not by {dom}"))
    for s in a.dkim_signatures:
        if s.get("l"):
            add(Sign("dkim_length", 10, f"{s.get('d')}'s signature covers only the first {s['l']} bytes of the body "
                                        "(l=): more can be added without breaking it"))
            break
    # other identities
    mid = a.message_id.rpartition("@")[2].lower()
    if mid and org and _org(mid) != org and not a.dkim_signatures:
        a.notes.append(f"its Message-ID comes from {mid}, not {dom}")
    # dates
    first = next((h.date for h in a.hops if h.date), None)
    if a.date and a.date > now.replace() and (a.date - now).total_seconds() > 3600:
        add(Sign("future_date", 10, f"it's dated in the future ({a.date:%Y-%m-%d %H:%M})"))
    if a.date and first and (first - a.date).total_seconds() > 3 * 86400:
        add(Sign("stale_date", 5, f"it says it was written {_duration((first - a.date).total_seconds())} before it "
                                  "was first handed on"))
    for h in a.hops:
        if h.delay is not None and h.delay < -300:
            a.notes.append(f"a hop is dated {_duration(-h.delay)} before the one before it (clocks out, or a hop "
                           "added by hand)")
            break
    # what's in it
    for att in a.attachments:
        nm = att["name"].lower()
        exts = re.findall(r"\.([a-z0-9]{1,5})(?=\.|$)", nm)
        if exts and exts[-1] in DANGEROUS_EXT:
            if len(exts) > 1 and exts[-2] in ("pdf", "doc", "docx", "xls", "xlsx", "jpg", "png", "txt", "zip"):
                add(Sign("double_extension", 35, f"{att['name']} looks like .{exts[-2]} but is .{exts[-1]}, a program"))
            else:
                add(Sign("program_attached", 30, f"{att['name']} is a program or script (.{exts[-1]})"))
        elif exts and exts[-1] in MACRO_EXT:
            add(Sign("macro_attached", 20, f"{att['name']} is an Office file that can hold macros"))
        elif exts and exts[-1] in ("html", "htm", "shtml", "svg"):
            add(Sign("html_attached", 15, f"{att['name']} is a web page sent as an attachment (often a fake sign-in)"))
    mismatched = 0
    for href, label in a.links:
        shown_url = re.search(r"(?i)\b((?:https?://)?(?:[\w-]+\.)+[a-z]{2,})(?:/\S*)?", label or "")
        if shown_url:
            shown_dom = re.sub(r"(?i)^https?://", "", shown_url.group(1)).lower()
            real = re.sub(r"(?i)^https?://", "", href).split("/")[0].split("@")[-1].split(":")[0].lower()
            if "." in shown_dom and _org(shown_dom) != _org(real):
                mismatched += 1
                if mismatched == 1:
                    add(Sign("link_mismatch", 30, f"a link shows {shown_dom} but goes to {real}"))
    worst = None
    for href, _label in a.links[:40]:
        try:
            got = assess(href, own)
        except Exception:                                         # noqa: BLE001 - one odd link isn't the point
            continue
        if worst is None or got.score > worst.score:
            worst = got
    if worst is not None and worst.score >= 50:
        add(Sign("suspicious_link", 25, f"a link in it looks suspicious ({worst.domain or worst.host}: "
                                        f"{max(worst.signs, key=lambda s: s.weight).detail})"))
    lure = [w for w in LURE_SUBJECT if w in a.subject.lower()]
    if lure and a.signs:
        add(Sign("lure_subject", 5, f"the subject pushes you to act ({lure[0]!r})"))


# --------------------------------------------------------------- network
def network_findings(a: Analysis, server: str | None = None,
                     ask: Callable[[str, str], Any] | None = None) -> list[Finding]:
    """Check the sender over DNS: whether its domain publishes DMARC, and how strong each DKIM
    signature's key is. Only run when asked (it contacts DNS servers)."""
    from .dns import DnsError, query
    from .mailauth import dmarc_findings, dkim_findings, parse_dmarc
    if ask is None:
        def ask(name: str, rtype: str) -> Any:                    # noqa: E306
            return query(name, rtype, server)
    out: list[Finding] = []
    dom = a.from_domain
    if dom:
        try:
            txts = ["".join(r.data["strings"]) for r in ask(f"_dmarc.{dom}", "TXT").records("TXT")]
        except DnsError as e:
            txts = []
            out.append(Finding("warn", f"couldn't look up {dom}'s DMARC: {e.message}"))
        dm = [t for t in txts if t.lower().replace(" ", "").startswith("v=dmarc1")]
        out += [Finding(f.level, f"{dom}: {f.text}") for f in dmarc_findings(parse_dmarc(dm[0]) if dm else None, dom,
                                                                              len(dm))]
    for sig in a.dkim_signatures:
        d, s = sig.get("d"), sig.get("s")
        if not d or not s:
            continue
        try:
            txts = ["".join(r.data["strings"]) for r in ask(f"{s}._domainkey.{d}", "TXT").records("TXT")]
        except DnsError as e:
            out.append(Finding("warn", f"couldn't look up {s}._domainkey.{d}: {e.message}"))
            continue
        keys = [t for t in txts if "p=" in t]
        if not keys:
            out.append(Finding("bad", f"{d} publishes no key for selector {s}: the signature can't be checked"))
            continue
        out += [Finding(f.level, f"{d} {f.text}") for f in dkim_findings(parse_dkim(keys[0], s))]
    return out
