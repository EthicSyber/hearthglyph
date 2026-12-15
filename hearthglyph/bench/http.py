"""Sending HTTP requests and looking at what comes back, with the time each part took.

Requests are written as plain text, the way ``.http`` files have them (VS Code's REST Client and
JetBrains use the same shape), so they can be kept in a file next to your code::

    @host = https://api.example.com
    @token = abc123

    ### List items
    GET {{host}}/items?limit=5
    Accept: application/json
    Authorization: Bearer {{token}}

    ### Make one
    POST {{host}}/items
    Content-Type: application/json

    {"name": "kindle"}

    from hearthglyph.bench.http import parse_requests, send
    resp = send(parse_requests(text)[0])
    resp.status, resp.timing, resp.json()

:func:`from_curl` reads a ``curl`` command and :func:`to_curl` writes one.
"""
from __future__ import annotations

import http.client
import json
import re
import shlex
import socket
import ssl
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Mapping

from ..errors import HearthValueError

__all__ = ["Request", "Response", "HttpError", "parse_requests", "parse_request", "variables", "send", "from_curl",
           "to_curl", "pretty_body", "history_entry", "MAX_BODY"]

MAX_BODY = 20 * 1024 * 1024           # responses are read up to this many bytes
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT")


class HttpError(HearthValueError):
    """A request that can't be read or sent (the message says why)."""


@dataclass
class Request:
    """One HTTP request."""
    method: str
    url: str
    headers: list[tuple[str, str]] = field(default_factory=list)
    body: bytes = b""
    name: str = ""
    follow: bool = True                  # follow redirects
    verify: bool = True                  # check the TLS certificate
    timeout: float = 30.0

    def header(self, name: str) -> str | None:
        """The first header called ``name`` (any case), or None."""
        low = name.lower()
        return next((v for k, v in self.headers if k.lower() == low), None)

    def text(self) -> str:
        """The request in ``.http`` form."""
        out = [f"### {self.name}"] if self.name else []
        out.append(f"{self.method} {self.url}")
        out += [f"{k}: {v}" for k, v in self.headers]
        if self.body:
            out += ["", self.body.decode("utf-8", "replace")]
        return "\n".join(out)


@dataclass
class Response:
    """What came back. ``timing`` holds milliseconds for each part: ``dns``, ``connect``, ``tls``,
    ``wait`` (until the first byte), ``download`` and ``total``."""
    status: int
    reason: str
    headers: list[tuple[str, str]]
    body: bytes
    url: str
    version: str = ""
    timing: dict[str, float] = field(default_factory=dict)
    truncated: bool = False
    redirects: list[tuple[int, str]] = field(default_factory=list)   # (status, where it pointed)
    ip: str = ""
    tls: str = ""                        # the TLS version, for https

    def header(self, name: str) -> str | None:
        low = name.lower()
        return next((v for k, v in self.headers if k.lower() == low), None)

    @property
    def content_type(self) -> str:
        return (self.header("content-type") or "").split(";")[0].strip().lower()

    @property
    def charset(self) -> str:
        m = re.search(r"charset=([\w\-]+)", self.header("content-type") or "", re.I)
        return m.group(1) if m else "utf-8"

    @property
    def text(self) -> str:
        """The body as text (in its charset; bytes that don't fit are replaced)."""
        try:
            return self.body.decode(self.charset, "replace")
        except LookupError:
            return self.body.decode("utf-8", "replace")

    def json(self) -> Any:
        """The body as JSON.

        :raises HttpError: if it isn't JSON
        """
        try:
            return json.loads(self.text)
        except ValueError as e:
            raise HttpError(f"the response isn't JSON: {e}") from e

    @property
    def is_json(self) -> bool:
        if "json" in self.content_type:
            return True
        s = self.body.lstrip()[:1]
        if s in (b"{", b"["):
            try:
                json.loads(self.text)
                return True
            except ValueError:
                return False
        return False

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 400


# ======================================================================== the text form
_VAR = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")


def variables(text: str) -> dict[str, str]:
    """The ``@name = value`` lines in a request file (later ones may use earlier ones)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"\s*@([\w.\-]+)\s*=\s*(.*?)\s*$", line)
        if m:
            out[m.group(1)] = _fill(m.group(2), out)
    return out


def _fill(text: str, values: Mapping[str, str], strict: bool = False) -> str:
    def one(m: re.Match) -> str:
        key = m.group(1)
        if key in values:
            return str(values[key])
        if strict:
            raise HttpError(f"{{{{{key}}}}} isn't set", hint=f"add a line like @{key} = value")
        return m.group(0)
    return _VAR.sub(one, text)


def parse_request(text: str, values: Mapping[str, str] | None = None, name: str = "") -> Request:
    """Read one request: a ``METHOD URL`` line (the method may be left out: GET), header lines,
    a blank line, then the body. ``{{name}}`` is filled in from ``values``; ``#`` and ``//``
    lines before the request line are comments.

    :raises HttpError: if there's no request line, a header is malformed, or a value isn't set
    """
    values = dict(values or {})
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith(("#", "//", "@"))):
        m = re.match(r"\s*#\s*@name\s+(.+)", lines[i])
        if m:
            name = m.group(1).strip()
        i += 1
    if i >= len(lines):
        raise HttpError("there's no request in it", hint="start with a line like: GET https://example.com/")
    first = _fill(lines[i].strip(), values, strict=True)
    parts = first.split()
    if parts and parts[0].upper() in METHODS:
        method, rest = parts[0].upper(), parts[1:]
    else:
        method, rest = "GET", parts
    if not rest:
        raise HttpError(f"{first!r} has no URL", hint="e.g. GET https://example.com/")
    url = rest[0]
    if len(rest) > 1 and not rest[1].upper().startswith("HTTP/"):
        raise HttpError(f"{first!r} should be METHOD URL", hint="put spaces in a URL as %20")
    if not re.match(r"https?://", url, re.I):
        url = "http://" + url if not url.startswith("/") else url
    if not re.match(r"https?://[^/\s]", url, re.I):
        raise HttpError(f"{url!r} isn't a full http(s) URL", hint="e.g. https://example.com/path")
    i += 1
    while i < len(lines) and lines[i].strip().startswith(("?", "&")):   # a query spread over lines
        url += lines[i].strip()
        i += 1
    headers: list[tuple[str, str]] = []
    while i < len(lines) and lines[i].strip():
        line = _fill(lines[i], values, strict=True)
        if line.lstrip().startswith(("#", "//")):
            i += 1
            continue
        if ":" not in line:
            raise HttpError(f"{line.strip()!r} isn't a header", hint="headers look like Name: value")
        k, v = line.split(":", 1)
        headers.append((k.strip(), v.strip()))
        i += 1
    body = "\n".join(lines[i + 1:]).strip("\n") if i < len(lines) else ""
    body = _fill(body, values, strict=True)
    return Request(method, url, headers, body.encode("utf-8"), name)


def parse_requests(text: str, values: Mapping[str, str] | None = None) -> list[Request]:
    """Every request in a file: they're separated by lines starting ``###`` (the rest of that
    line names the request). ``@name = value`` lines set values for ``{{name}}``."""
    found = {**variables(text), **dict(values or {})}
    chunks: list[tuple[str, list[str]]] = [("", [])]
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith("###"):
            chunks.append((line[3:].strip(), []))
        elif re.match(r"\s*@[\w.\-]+\s*=", line):
            continue
        else:
            chunks[-1][1].append(line)
    out = []
    for name, lines in chunks:
        body = "\n".join(lines)
        if not any(ln.strip() and not ln.lstrip().startswith(("#", "//")) for ln in lines):
            continue
        out.append(parse_request(body, found, name))
    return out


# ======================================================================== curl
def from_curl(command: str) -> Request:
    """A request from a ``curl`` command (the options people use most: ``-X``, ``-H``, ``-d`` and
    its kinds, ``--json``, ``-u``, ``-A``, ``-e``, ``-b``, ``-L``, ``-k``, ``-I``, ``-G``,
    ``--url``, ``-m``). Line continuations (``\\``) are fine.

    :raises HttpError: if it isn't a curl command or has no URL
    """
    try:
        words = shlex.split(command.replace("\\\n", " ").replace("\\\r\n", " "))
    except ValueError as e:
        raise HttpError(f"can't read that command: {e}") from e
    if not words or words[0] not in ("curl", "curl.exe"):
        raise HttpError("that isn't a curl command")
    method = ""
    url = ""
    headers: list[tuple[str, str]] = []
    data: list[str] = []
    get = follow = False
    verify = True
    timeout = 30.0
    head = False
    it = iter(words[1:])
    for w in it:
        if w in ("-X", "--request"):
            method = next(it, "GET").upper()
        elif w.startswith("-X") and len(w) > 2:
            method = w[2:].upper()
        elif w in ("-H", "--header"):
            h = next(it, "")
            if ":" in h:
                k, v = h.split(":", 1)
                headers.append((k.strip(), v.strip()))
        elif w in ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii"):
            data.append(next(it, ""))
        elif w == "--data-urlencode":
            v = next(it, "")
            k, _, val = v.partition("=")
            data.append(f"{k}={urllib.parse.quote(val, safe='')}" if _ else urllib.parse.quote(v, safe=""))
        elif w == "--json":
            data.append(next(it, ""))
            headers += [("Content-Type", "application/json"), ("Accept", "application/json")]
        elif w in ("-u", "--user"):
            import base64
            headers.append(("Authorization", "Basic " + base64.b64encode(next(it, "").encode()).decode()))
        elif w in ("-A", "--user-agent"):
            headers.append(("User-Agent", next(it, "")))
        elif w in ("-e", "--referer"):
            headers.append(("Referer", next(it, "")))
        elif w in ("-b", "--cookie"):
            headers.append(("Cookie", next(it, "")))
        elif w in ("-L", "--location"):
            follow = True
        elif w in ("-k", "--insecure"):
            verify = False
        elif w in ("-I", "--head"):
            head = True
        elif w in ("-G", "--get"):
            get = True
        elif w in ("-m", "--max-time"):
            try:
                timeout = float(next(it, "30"))
            except ValueError:
                pass
        elif w == "--url":
            url = next(it, "")
        elif w in ("-o", "--output", "-w", "--write-out", "--connect-timeout", "-x", "--proxy", "-c",
                   "--cookie-jar", "--retry"):
            next(it, None)                              # options with a value that don't change the request
        elif w.startswith("-"):
            continue                                    # -s, -v, --compressed and friends
        elif not url:
            url = w
    if not url:
        raise HttpError("the curl command has no URL")
    if not re.match(r"https?://", url, re.I):
        url = "http://" + url
    body = "&".join(data).encode("utf-8")
    if get and body:
        url += ("&" if "?" in url else "?") + body.decode()
        body = b""
    if not method:
        method = "HEAD" if head else ("POST" if body else "GET")
    if body and not any(k.lower() == "content-type" for k, _ in headers):
        headers.append(("Content-Type", "application/x-www-form-urlencoded"))
    return Request(method, url, headers, body, follow=follow, verify=verify, timeout=timeout)


def to_curl(req: Request) -> str:
    """The request as a ``curl`` command."""
    parts = ["curl"]
    if req.method != "GET" or (req.method == "GET" and req.body):
        parts += ["-X", req.method]
    if req.follow:
        parts.append("-L")
    if not req.verify:
        parts.append("-k")
    for k, v in req.headers:
        parts += ["-H", f"{k}: {v}"]
    if req.body:
        parts += ["--data-raw", req.body.decode("utf-8", "replace")]
    parts.append(req.url)
    return " ".join(shlex.quote(p) for p in parts)


# ======================================================================== sending
def _ms(a: float, b: float) -> float:
    return round((b - a) * 1000, 1)


def _one(req: Request, url: str, method: str, body: bytes, timing: dict[str, float]) -> tuple[Any, Any, str, str]:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise HttpError(f"only http and https are supported, not {parts.scheme}:")
    host = parts.hostname or ""
    if not host:
        raise HttpError(f"{url!r} has no host")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    t0 = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise HttpError(f"couldn't find {host}: {e.strerror or e}") from e
    t1 = time.perf_counter()
    timing["dns"] = timing.get("dns", 0) + _ms(t0, t1)
    sock = None
    ip = ""
    last: OSError | None = None
    for family, kind, proto, _name, addr in infos:
        try:
            sock = socket.socket(family, kind, proto)
            sock.settimeout(req.timeout)
            sock.connect(addr)
            ip = addr[0]
            break
        except OSError as e:
            last = e
            if sock is not None:
                sock.close()
            sock = None
    if sock is None:
        raise HttpError(f"couldn't connect to {host}:{port}: {getattr(last, 'strerror', None) or last}")
    t2 = time.perf_counter()
    timing["connect"] = timing.get("connect", 0) + _ms(t1, t2)
    tls = ""
    if parts.scheme == "https":
        ctx = ssl.create_default_context()
        if not req.verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        try:
            sock = ctx.wrap_socket(sock, server_hostname=host)
        except ssl.SSLCertVerificationError as e:
            sock.close()
            raise HttpError(f"the certificate isn't trusted: {e.verify_message or e}",
                            hint="turn certificate checks off for this request if you trust it") from e
        except (ssl.SSLError, OSError) as e:
            sock.close()
            raise HttpError(f"the secure connection failed: {e}") from e
        tls = sock.version() or ""
        timing["tls"] = timing.get("tls", 0) + _ms(t2, time.perf_counter())
    conn = (http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection)(
        host, port, timeout=req.timeout)
    conn.sock = sock
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    headers = dict()
    for k, v in req.headers:
        headers[k] = v
    if not any(k.lower() == "user-agent" for k in headers):
        headers["User-Agent"] = "hearthglyph-http/1"
    if body and not any(k.lower() == "content-length" for k in headers):
        headers["Content-Length"] = str(len(body))
    t3 = time.perf_counter()
    try:
        conn.request(method, path, body=body or None, headers=headers)
        resp = conn.getresponse()
    except (OSError, http.client.HTTPException) as e:
        conn.close()
        raise HttpError(f"the request failed: {getattr(e, 'strerror', None) or e}") from e
    t4 = time.perf_counter()
    timing["wait"] = timing.get("wait", 0) + _ms(t3, t4)
    return conn, resp, ip, tls


def send(req: Request) -> Response:
    """Send a request (following redirects if ``req.follow``) and read the response.

    :raises HttpError: if the name can't be found, the connection fails, the certificate isn't
        trusted (with ``req.verify``), or the request times out
    """
    start = time.perf_counter()
    timing: dict[str, float] = {}
    url, method, body = req.url, req.method, req.body
    redirects: list[tuple[int, str]] = []
    for _ in range(11):
        conn, resp, ip, tls = _one(req, url, method, body, timing)
        location = resp.getheader("location")
        if req.follow and resp.status in (301, 302, 303, 307, 308) and location:
            resp.read(64 * 1024)
            conn.close()
            nxt = urllib.parse.urljoin(url, location)
            redirects.append((resp.status, nxt))
            if resp.status == 303 or (resp.status in (301, 302) and method == "POST"):
                method, body = "GET", b""
            url = nxt
            continue
        t = time.perf_counter()
        try:
            data = resp.read(MAX_BODY + 1) if method != "HEAD" else b""
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            raise HttpError(f"the response was cut off: {e}") from e
        timing["download"] = _ms(t, time.perf_counter())
        conn.close()
        timing["total"] = _ms(start, time.perf_counter())
        version = {10: "HTTP/1.0", 11: "HTTP/1.1"}.get(resp.version, "")
        return Response(resp.status, resp.reason, list(resp.getheaders()), data[:MAX_BODY], url, version, timing,
                        len(data) > MAX_BODY, redirects, ip, tls)
    raise HttpError("more than 10 redirects", hint="it may be going round in circles")


def history_entry(req: Request, resp: Response | None, error: str | None = None) -> dict[str, Any]:
    """A small record of a request for the history list."""
    return {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "method": req.method, "url": req.url, "text": req.text(),
            "status": resp.status if resp else None, "ms": resp.timing.get("total") if resp else None,
            "error": error}


def pretty_body(resp: Response, limit: int = 2_000_000) -> str:
    """The body as text for reading: JSON indented, everything else as it is."""
    if resp.is_json:
        try:
            return json.dumps(resp.json(), indent=2, ensure_ascii=False)[:limit]
        except HttpError:
            pass
    return resp.text[:limit]
