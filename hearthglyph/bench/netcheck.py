"""Network checks for a URL, run only when asked: DNS, the TLS certificate, where its redirects
lead, the final page's headers, and how old the domain is.

These *do* contact the site (and, for the domain's age, a registry). They're careful about it:
no cookies are sent or kept, no scripts run, pages are read only up to a size limit, every step
has a timeout, only ``http`` and ``https`` are followed, and addresses inside your own network
(``192.168.x.x``, ``localhost``...) are refused unless you allow them, so a link can't use this
to poke at your own machines.
"""
from __future__ import annotations

import concurrent.futures
import datetime as _dt
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import tempfile
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .suffixes import split_domain
from .url import Assessment, Sign, UrlError, assess

__all__ = ["NetReport", "Hop", "CertInfo", "DomainAge", "resolve", "certificate", "follow", "domain_age",
           "missing_headers", "check", "USER_AGENT", "CHECKS"]

USER_AGENT = "hearthglyph-url-check/1 (+https://github.com/EthicSyber/hearthglyph; no cookies, no scripts)"
CHECKS = ("dns", "tls", "redirects", "age")
SECURITY_HEADERS = {
    "strict-transport-security": "HSTS: tells browsers to always use https",
    "content-security-policy": "CSP: limits what the page can load and run",
    "x-content-type-options": "stops browsers guessing file types",
    "referrer-policy": "limits what the page leaks to the sites it links to",
}


class Refused(Exception):
    """A hop that wasn't made on purpose (a private address, a scheme other than http/https)."""


def _private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified


def _with_timeout(fn: Callable[[], Any], timeout: float) -> Any:
    pool = concurrent.futures.ThreadPoolExecutor(1)
    try:
        return pool.submit(fn).result(timeout=timeout)
    finally:
        pool.shutdown(wait=False)


# ======================================================================== DNS
def resolve(host: str, timeout: float = 5.0) -> list[str]:
    """The addresses a name points to (IPv4 and IPv6), or ``[]`` if it doesn't resolve.

    :raises TimeoutError: if the lookup takes longer than ``timeout``
    """
    def look() -> list[str]:
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError):
            return []
        out: list[str] = []
        for *_x, addr in infos:
            if addr[0] not in out:
                out.append(addr[0])
        return out
    try:
        return _with_timeout(look, timeout)
    except concurrent.futures.TimeoutError as e:
        raise TimeoutError(f"looking up {host} took more than {timeout:g}s") from e


# ======================================================================== TLS
@dataclass
class CertInfo:
    """A TLS certificate, as far as it could be read."""
    trusted: bool
    problem: str = ""                         # why it isn't trusted, in plain words
    subject: str = ""
    issuer: str = ""
    names: list[str] = field(default_factory=list)
    not_before: _dt.datetime | None = None
    not_after: _dt.datetime | None = None
    version: str = ""                         # TLS version negotiated

    @property
    def days_left(self) -> int | None:
        return None if self.not_after is None else (self.not_after - _now()).days

    @property
    def age_days(self) -> int | None:
        return None if self.not_before is None else (_now() - self.not_before).days


def _now() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _cert_time(text: str | None) -> _dt.datetime | None:
    if not text:
        return None
    try:
        return _dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(text), _dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def _name(parts: Any) -> str:
    try:
        d = {k: v for rdn in parts for k, v in rdn}
    except (TypeError, ValueError):
        return ""
    return d.get("commonName") or d.get("organizationName") or ", ".join(f"{k}={v}" for k, v in d.items())


def _fill(info: CertInfo, cert: dict) -> CertInfo:
    info.subject = _name(cert.get("subject", ()))
    info.issuer = " / ".join(x for x in (_name(cert.get("issuer", ())),) if x)
    org = {k: v for rdn in cert.get("issuer", ()) for k, v in rdn}.get("organizationName")
    if org and org not in info.issuer:
        info.issuer = f"{info.issuer} ({org})" if info.issuer else org
    info.names = [v for k, v in cert.get("subjectAltName", ()) if k in ("DNS", "IP Address")]
    info.not_before = _cert_time(cert.get("notBefore"))
    info.not_after = _cert_time(cert.get("notAfter"))
    return info


def _decode_der(der: bytes) -> dict:
    """Read a certificate the system didn't trust (CPython's own decoder; {} if unavailable)."""
    decode = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decode is None or not der:
        return {}
    fd, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(ssl.DER_cert_to_PEM_cert(der))
        return decode(path)
    except (ssl.SSLError, ValueError, OSError):
        return {}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _explain(err: Exception) -> str:
    text = str(getattr(err, "verify_message", "") or err)
    low = text.lower()
    if "expired" in low:
        return "the certificate has expired"
    if "self-signed" in low or "self signed" in low:
        return "the certificate is self-signed: nobody vouches for it"
    if "hostname mismatch" in low or "doesn't match" in low or "not valid for" in low:
        return "the certificate is for a different name"
    if "unable to get local issuer" in low or "unknown ca" in low:
        return "the certificate was issued by someone your computer doesn't trust"
    if "not yet valid" in low:
        return "the certificate isn't valid yet"
    return text


def certificate(host: str, port: int = 443, timeout: float = 8.0, context: ssl.SSLContext | None = None,
                allow_private: bool = False) -> CertInfo:
    """Connect and read the TLS certificate. A certificate that isn't trusted is still read, and
    ``problem`` says why it isn't.

    :raises OSError: if the connection can't be made at all
    :raises Refused: for an address inside your own network (unless ``allow_private``)
    """
    _guard(host, allow_private, timeout)
    ctx = context or ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                info = _fill(CertInfo(True), tls.getpeercert() or {})
                info.version = tls.version() or ""
                return info
    except ssl.SSLCertVerificationError as e:
        problem = _explain(e)
    except ssl.SSLError as e:
        problem = f"the secure connection failed ({e.reason or e})"
    loose = ssl.create_default_context()
    loose.check_hostname = False
    loose.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with loose.wrap_socket(sock, server_hostname=host) as tls:
            info = _fill(CertInfo(False, problem), _decode_der(tls.getpeercert(binary_form=True) or b""))
            info.version = tls.version() or ""
            return info


# ======================================================================== redirects
@dataclass
class Hop:
    """One request in a redirect chain."""
    url: str
    status: int | None = None
    location: str | None = None
    ip: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    ms: int = 0
    title: str = ""
    error: str = ""
    note: str = ""


def _guard(host: str, allow_private: bool, timeout: float) -> str | None:
    """The address ``host`` goes to; refuses ones inside your own network unless allowed."""
    try:
        addrs = [host.strip("[]")] if _is_ip(host) else resolve(host, timeout)
    except TimeoutError:
        addrs = []
    if not allow_private:
        for a in addrs:
            if _private(a):
                raise Refused(f"{host} is inside your own network ({a}); not visited")
    return addrs[0] if addrs else None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _title(body: bytes) -> str:
    m = re.search(rb"<title[^>]*>(.*?)</title>", body, re.I | re.S)
    if not m:
        return ""
    import html
    return re.sub(r"\s+", " ", html.unescape(m.group(1).decode("utf-8", "replace"))).strip()[:200]


def _page_redirect(body: bytes) -> tuple[str | None, str]:
    """A redirect written into the page: ``<meta http-equiv=refresh>`` (followed) or JavaScript
    (noted, never run)."""
    m = re.search(rb"<meta[^>]+http-equiv=[\"']?refresh[\"']?[^>]*content=[\"']?\s*\d*\s*;?\s*url\s*=\s*"
                  rb"[\"']?([^\"'>\s]+)", body, re.I)
    if m:
        return m.group(1).decode("utf-8", "replace"), "a meta refresh in the page"
    if re.search(rb"(window\.|document\.)?location(\.href)?\s*=|location\.replace\(", body):
        return None, "the page may send you on with JavaScript (not run here)"
    return None, ""


def follow(url: str, max_hops: int = 10, timeout: float = 8.0, max_bytes: int = 256 * 1024,
           allow_private: bool = False, context: ssl.SSLContext | None = None) -> list[Hop]:
    """Follow a URL's redirects, one request at a time, and return every hop.

    No cookies, no scripts; only ``http`` and ``https``; at most ``max_bytes`` read from each
    page. A ``<meta refresh>`` counts as a redirect; a JavaScript one is noted, never run.
    """
    hops: list[Hop] = []
    seen: set[str] = set()
    current = url
    for _ in range(max_hops):
        hop = Hop(current)
        hops.append(hop)
        if current in seen:
            hop.error = "it loops back to an address it already visited"
            break
        seen.add(current)
        parts = urllib.parse.urlsplit(current)
        if parts.scheme not in ("http", "https"):
            hop.error = f"stopped: {parts.scheme}: addresses aren't followed"
            break
        host = parts.hostname or ""
        try:
            hop.ip = _guard(host, allow_private, timeout)
            port = parts.port or (443 if parts.scheme == "https" else 80)
            if parts.scheme == "https":
                ctx = context or ssl.create_default_context()
                conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout,
                                                                                context=ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            start = time.monotonic()
            conn.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.5",
                                               "Accept-Encoding": "identity", "Connection": "close"})
            resp = conn.getresponse()
            body = resp.read(max_bytes)
            hop.ms = int((time.monotonic() - start) * 1000)
            hop.status = resp.status
            hop.headers = {k.lower(): v for k, v in resp.getheaders()}
            conn.close()
        except Refused as e:
            hop.error = str(e)
            break
        except ssl.SSLCertVerificationError as e:
            hop.error = _explain(e)
            break
        except (OSError, http.client.HTTPException, ValueError) as e:
            hop.error = f"couldn't connect: {getattr(e, 'strerror', None) or e}"
            break
        if 300 <= (hop.status or 0) < 400 and hop.headers.get("location"):
            hop.location = urllib.parse.urljoin(current, hop.headers["location"])
            current = hop.location
            continue
        if "html" in hop.headers.get("content-type", "html"):
            hop.title = _title(body)
            target, note = _page_redirect(body)
            hop.note = note
            if target:
                hop.location = urllib.parse.urljoin(current, target)
                current = hop.location
                continue
        break
    else:
        hops[-1].error = hops[-1].error or f"stopped after {max_hops} redirects"
    return hops


def missing_headers(headers: dict[str, str]) -> list[str]:
    """Security headers a page doesn't send: ``["HSTS: ...", ...]``."""
    have = {k.lower() for k in headers}
    out = [why for name, why in SECURITY_HEADERS.items() if name not in have]
    if "x-frame-options" not in have and "frame-ancestors" not in headers.get("content-security-policy", ""):
        out.append("X-Frame-Options / frame-ancestors: stops other sites framing the page")
    return out


# ======================================================================== domain age
@dataclass
class DomainAge:
    """When a domain was registered, from RDAP (the registries' own service) or WHOIS."""
    domain: str
    created: _dt.datetime | None = None
    registrar: str = ""
    source: str = ""
    error: str = ""

    @property
    def days(self) -> int | None:
        return None if self.created is None else (_now() - self.created).days


def _parse_date(text: str) -> _dt.datetime | None:
    t = text.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d", "%d-%b-%Y", "%Y.%m.%d", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%Y"):
        try:
            d = _dt.datetime.fromisoformat(t) if fmt is None else _dt.datetime.strptime(t.split()[0], fmt)
        except ValueError:
            continue
        return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)
    return None


def _rdap(domain: str, base: str, timeout: float, context: ssl.SSLContext | None) -> DomainAge:
    url = base.rstrip("/") + "/domain/" + urllib.parse.quote(domain)
    for _ in range(5):                                 # rdap.org redirects to the right registry
        parts = urllib.parse.urlsplit(url)
        cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        kw: dict[str, Any] = {"context": context} if parts.scheme == "https" and context else {}
        conn = cls(parts.hostname, parts.port, timeout=timeout, **kw)
        conn.request("GET", parts.path + (f"?{parts.query}" if parts.query else ""),
                     headers={"User-Agent": USER_AGENT, "Accept": "application/rdap+json, application/json"})
        resp = conn.getresponse()
        body = resp.read(512 * 1024)
        conn.close()
        if resp.status in (301, 302, 303, 307, 308) and resp.getheader("location"):
            url = urllib.parse.urljoin(url, resp.getheader("location"))
            continue
        if resp.status == 404:
            return DomainAge(domain, source="RDAP", error="the registry has no record of it")
        if resp.status != 200:
            return DomainAge(domain, source="RDAP", error=f"RDAP answered {resp.status}")
        data = json.loads(body)
        age = DomainAge(domain, source="RDAP")
        for ev in data.get("events", []):
            if ev.get("eventAction") == "registration":
                age.created = _parse_date(str(ev.get("eventDate", "")))
        for ent in data.get("entities", []):
            if "registrar" in ent.get("roles", []):
                for item in (ent.get("vcardArray") or [None, []])[1]:
                    if item and item[0] == "fn":
                        age.registrar = str(item[3])
        if age.created is None:
            age.error = "the registry didn't say when it was registered"
        return age
    return DomainAge(domain, source="RDAP", error="too many redirects")


_CREATED = re.compile(r"^\s*(?:creation date|created(?: on)?|registered(?: on)?|registration time|domain registration "
                      r"date|created date|record created)\s*[:.]+\s*(.+)$", re.I | re.M)


def _whois_query(server: str, query: str, port: int, timeout: float) -> str:
    with socket.create_connection((server, port), timeout=timeout) as s:
        s.sendall(query.encode("idna") + b"\r\n")
        chunks = []
        while sum(len(c) for c in chunks) < 256 * 1024:
            c = s.recv(4096)
            if not c:
                break
            chunks.append(c)
    return b"".join(chunks).decode("utf-8", "replace")


def _whois(domain: str, server: str, port: int, timeout: float) -> DomainAge:
    text = _whois_query(server, domain, port, timeout)
    refer = re.search(r"^(?:refer|whois):\s*(\S+)", text, re.I | re.M)
    if refer and refer.group(1).lower() != server.lower() and not _CREATED.search(text):
        text = _whois_query(refer.group(1), domain, port, timeout)
    m = _CREATED.search(text)
    reg = re.search(r"^\s*registrar\s*:\s*(.+)$", text, re.I | re.M)
    age = DomainAge(domain, _parse_date(m.group(1)) if m else None, reg.group(1).strip() if reg else "", "WHOIS")
    if age.created is None:
        age.error = "WHOIS didn't say when it was registered"
    return age


def domain_age(domain: str, timeout: float = 8.0, rdap: str = "https://rdap.org",
               whois: tuple[str, int] = ("whois.iana.org", 43), context: ssl.SSLContext | None = None) -> DomainAge:
    """When ``domain`` (the registered name: ``example.co.uk``) was registered: RDAP first, then
    WHOIS. Never raises: problems are in ``error``."""
    reg = split_domain(domain)[1]
    first = DomainAge(reg)
    try:
        first = _rdap(reg, rdap, timeout, context)
        if first.created:
            return first
    except (OSError, http.client.HTTPException, ValueError) as e:
        first = DomainAge(reg, source="RDAP", error=f"RDAP: {e}")
    try:
        second = _whois(reg, whois[0], whois[1], timeout)
        if second.created or not first.error:
            return second if second.created else first
        return second
    except OSError as e:
        return DomainAge(reg, error=f"{first.error}; WHOIS: {e}".strip("; "))


# ======================================================================== all of it
@dataclass
class NetReport:
    """What the network checks found, and the extra warning signs they add."""
    url: str
    addresses: list[str] | None = None
    cert: CertInfo | None = None
    hops: list[Hop] = field(default_factory=list)
    age: DomainAge | None = None
    missing: list[str] = field(default_factory=list)
    final: Assessment | None = None            # the last address, assessed offline
    signs: list[Sign] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    def lines(self) -> list[str]:
        """The findings as plain lines (URLs defanged)."""
        from .url import defang
        out = []
        if self.addresses is not None:
            out.append("DNS: " + (", ".join(self.addresses) if self.addresses else "doesn't resolve"))
        c = self.cert
        if c is not None:
            state = "trusted" if c.trusted else f"NOT trusted: {c.problem}"
            out.append(f"TLS: {state}; for {c.subject or '?'}, from {c.issuer or '?'}")
            if c.not_after:
                out.append(f"     valid {c.not_before:%Y-%m-%d} to {c.not_after:%Y-%m-%d} "
                           f"({c.days_left} days left, issued {c.age_days} days ago)")
            if c.names:
                more = f" (+{len(c.names) - 6} more)" if len(c.names) > 6 else ""
                out.append(f"     names: {', '.join(c.names[:6])}{more}")
        for i, h in enumerate(self.hops):
            bits = [f"{h.status}" if h.status else "", f"{h.ms} ms" if h.status else "", h.ip or ""]
            out.append(f"{'Visit' if i == 0 else '  →'} {defang(h.url)}  " + " · ".join(b for b in bits if b))
            if h.title:
                out.append(f"     title: {h.title}")
            if h.note:
                out.append(f"     {h.note}")
            if h.error:
                out.append(f"     {h.error}")
        if self.missing:
            out.append("Missing security headers: " + "; ".join(m.split(":")[0] for m in self.missing))
        a = self.age
        if a is not None:
            if a.created:
                out.append(f"Domain: {a.domain} registered {a.created:%Y-%m-%d} ({a.days} days ago)"
                           + (f" with {a.registrar}" if a.registrar else "") + f" [{a.source}]")
            else:
                out.append(f"Domain: {a.domain}: {a.error}")
        for k, v in self.errors.items():
            out.append(f"{k}: {v}")
        return out

    def to_dict(self) -> dict[str, Any]:
        c, a = self.cert, self.age
        return {
            "addresses": self.addresses,
            "tls": None if c is None else {"trusted": c.trusted, "problem": c.problem or None, "subject": c.subject,
                                           "issuer": c.issuer, "names": c.names, "version": c.version,
                                           "not_before": c.not_before.isoformat() if c.not_before else None,
                                           "not_after": c.not_after.isoformat() if c.not_after else None},
            "redirects": [{"url": h.url, "status": h.status, "ip": h.ip, "ms": h.ms, "title": h.title or None,
                           "note": h.note or None, "error": h.error or None} for h in self.hops],
            "missing_headers": self.missing,
            "domain": None if a is None else {"domain": a.domain, "created": a.created.isoformat() if a.created
                                              else None, "registrar": a.registrar or None, "source": a.source,
                                              "error": a.error or None},
            "signs": [{"id": s.id, "weight": s.weight, "detail": s.detail} for s in self.signs],
            "errors": self.errors}


def check(target: "str | Assessment", checks: Iterable[str] = CHECKS, timeout: float = 8.0,
          allow_private: bool = False, own: Iterable[str] = (), context: ssl.SSLContext | None = None,
          rdap: str = "https://rdap.org", whois: tuple[str, int] = ("whois.iana.org", 43)) -> NetReport:
    """Run the network checks on a URL (or an :func:`~hearthglyph.bench.url.assess` result).

    :param checks: any of ``"dns"``, ``"tls"``, ``"redirects"``, ``"age"``
    :param allow_private: also visit addresses inside your own network
    """
    a = target if isinstance(target, Assessment) else assess(target, list(own))
    checks = set(checks)
    rep = NetReport(a.url)
    host = a.ip or a.host_ascii
    add = rep.signs.append
    if "dns" in checks and not a.ip:
        try:
            rep.addresses = resolve(host, timeout)
            if not rep.addresses:
                add(Sign("no_dns", 10, f"{host} doesn't resolve: the site is gone, or not set up yet"))
        except TimeoutError as e:
            rep.errors["DNS"] = str(e)
    if "tls" in checks and (a.scheme == "https" or "redirects" not in checks):
        try:
            rep.cert = certificate(host, a.port or 443, timeout, context, allow_private)
            c = rep.cert
            if not c.trusted:
                add(Sign("bad_cert", 30, f"its certificate isn't trusted: {c.problem}"))
            elif c.age_days is not None and c.age_days <= 7:
                add(Sign("new_cert", 10, f"its certificate was issued {c.age_days} days ago"))
        except Refused as e:
            rep.errors["TLS"] = str(e)
        except OSError as e:
            rep.errors["TLS"] = f"no secure connection: {getattr(e, 'strerror', None) or e}"
    if "redirects" in checks:
        rep.hops = follow(a.url, timeout=timeout, allow_private=allow_private, context=context)
        last = rep.hops[-1] if rep.hops else None
        if last is not None and last.status:
            rep.missing = missing_headers(last.headers)
            if last.url != a.url:
                try:
                    rep.final = assess(last.url, list(own))
                except UrlError:
                    rep.final = None
        start_domain = a.domain or a.ip
        others = []
        for h in rep.hops[1:]:
            try:
                d = assess(h.url).domain
            except UrlError:
                continue
            if d and d != start_domain and d not in others:
                others.append(d)
        if others:
            add(Sign("redirects_away", 10, f"it sends you on to another site: {' → '.join(others)}"))
        if len(rep.hops) > 4:
            add(Sign("many_redirects", 5, f"{len(rep.hops) - 1} redirects in a row"))
        if any(h.note.startswith("the page may") for h in rep.hops):
            add(Sign("script_redirect", 10, "the page may redirect with JavaScript"))
        if rep.final is not None and rep.final.signs:
            worst = max(rep.final.signs, key=lambda s: s.weight)
            add(Sign("final_page", min(30, worst.weight), f"where it ends up: {worst.detail}"))
    if "age" in checks and a.domain:
        rep.age = domain_age(a.domain, timeout, rdap, whois, context)
        days = rep.age.days
        if days is not None and days < 30:
            add(Sign("new_domain", 30, f"the domain was registered {days} days ago"))
        elif days is not None and days < 180:
            add(Sign("young_domain", 10, f"the domain was registered {days} days ago"))
    return rep
