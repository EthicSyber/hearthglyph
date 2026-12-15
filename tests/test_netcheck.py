"""Network checks for hearthglyph url, against local servers only: redirects, page redirects, loops,
refusing private addresses, TLS certificates, RDAP and WHOIS, the screen and the command line.
Nothing here touches the internet."""
from __future__ import annotations

import datetime as dt
import http.server
import json
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import threading

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import netcheck
from hearthglyph.bench.netcheck import (CertInfo, DomainAge, NetReport, certificate, check, domain_age, follow,
                                        missing_headers, resolve)
from hearthglyph.bench.url import assess, defang_text, extract_indicators, refang
from hearthglyph.bench.url_ui import UrlScene
from hearthglyph.term import App, Store


# ------------------------------------------------------------------ a little web server
class Handler(http.server.BaseHTTPRequestHandler):
    routes: dict = {}
    seen: list = []

    def do_GET(self):  # noqa: N802 - http.server's name
        Handler.seen.append((self.path, dict(self.headers)))
        status, headers, body = Handler.routes.get(self.path, (404, {}, b"nope"))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v.replace("PORT", str(self.server.server_address[1])))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass                                       # the checker stopped reading on purpose (max_bytes)

    def log_message(self, *a):
        pass


class QuietServer(socketserver.ThreadingTCPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass                                           # a client hanging up early isn't news here


@pytest.fixture
def web():
    Handler.seen = []
    srv = QuietServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    page = b"<html><head><title>Sign in  to\nyour &amp; account</title></head><body>hi</body></html>"
    Handler.routes = {
        "/start": (302, {"Location": "/two"}, b""),
        "/two": (301, {"Location": "http://127.0.0.1:PORT/end?x=1"}, b""),
        "/end?x=1": (200, {"Content-Type": "text/html", "Strict-Transport-Security": "max-age=1"}, page),
        "/meta": (200, {"Content-Type": "text/html"},
                  b'<meta http-equiv="refresh" content="0; url=/end?x=1">'),
        "/js": (200, {"Content-Type": "text/html"}, b"<script>window.location='https://evil.example'</script>"),
        "/loop": (302, {"Location": "/loop2"}, b""), "/loop2": (302, {"Location": "/loop"}, b""),
        "/away": (302, {"Location": "javascript:alert(1)"}, b""),
        "/big": (200, {"Content-Type": "text/html"}, b"<title>big</title>" + b"x" * 2_000_000),
    }
    yield base
    srv.shutdown()
    srv.server_close()


# ------------------------------------------------------------------ redirects
def test_following_redirects_without_cookies_or_scripts(web):
    hops = follow(web + "/start", allow_private=True)
    assert [h.status for h in hops] == [302, 301, 200]
    assert hops[-1].url == web + "/end?x=1" and hops[-1].title == "Sign in to your & account"
    assert hops[0].ip == "127.0.0.1" and all(h.ms >= 0 for h in hops)
    sent = [h for _p, h in Handler.seen]
    assert all("Cookie" not in h and h["User-Agent"] == netcheck.USER_AGENT for h in sent)
    assert missing_headers(hops[-1].headers) and not any(m.startswith("HSTS") for m in missing_headers(
        hops[-1].headers))


def test_page_redirects_loops_and_refusals(web):
    hops = follow(web + "/meta", allow_private=True)
    assert len(hops) == 2 and "meta refresh" in hops[0].note and hops[1].status == 200
    hops = follow(web + "/js", allow_private=True)
    assert len(hops) == 1 and "JavaScript (not run here)" in hops[0].note
    hops = follow(web + "/loop", allow_private=True)
    assert "loops back" in hops[-1].error
    hops = follow(web + "/away", allow_private=True)
    assert "javascript: addresses aren't followed" in hops[-1].error
    Handler.seen.clear()
    hops = follow(web + "/start")                      # not allowed: 127.0.0.1 is our own machine
    assert len(hops) == 1 and "inside your own network" in hops[0].error and Handler.seen == []
    hops = follow(web + "/start", max_hops=2, allow_private=True)
    assert "stopped after 2 redirects" in hops[-1].error
    hops = follow("http://127.0.0.1:1/", allow_private=True, timeout=2)
    assert "couldn't connect" in hops[0].error


def test_big_pages_are_read_only_so_far(web):
    hops = follow(web + "/big", allow_private=True, max_bytes=1000)
    assert hops[-1].title == "big"


def test_resolve():
    assert "127.0.0.1" in resolve("localhost") or "::1" in resolve("localhost")
    assert resolve("no-such-name.invalid") == []


# ------------------------------------------------------------------ TLS
@pytest.fixture(scope="module")
def tls_server(tmp_path_factory):
    if not shutil.which("openssl") or sys.platform == "win32":     # Git's openssl on Windows rewrites "/CN=..."
        pytest.skip("needs the openssl command to make a test certificate")
    d = tmp_path_factory.mktemp("tls")
    key, crt = d / "key.pem", d / "crt.pem"
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out",
                        str(crt), "-days", "30", "-subj", "/CN=test.local/O=Hearth Test",
                        "-addext", "subjectAltName=DNS:test.local,IP:127.0.0.1"], capture_output=True)
    if r.returncode:
        pytest.skip("openssl couldn't make a test certificate")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    stop = threading.Event()

    def serve():
        sock.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            try:
                with ctx.wrap_socket(conn, server_side=True) as t:
                    t.recv(1024)
            except (ssl.SSLError, OSError):
                pass
    th = threading.Thread(target=serve, daemon=True)
    th.start()
    yield sock.getsockname()[1], crt
    stop.set()
    sock.close()


def test_an_untrusted_certificate_is_still_read(tls_server):
    port, crt = tls_server
    info = certificate("127.0.0.1", port, timeout=5, allow_private=True)
    assert not info.trusted and "self-signed" in info.problem
    assert info.subject == "test.local" and "Hearth Test" in info.issuer and "127.0.0.1" in info.names
    assert 29 <= info.days_left <= 30 and info.age_days == 0 and info.version.startswith("TLS")
    trusting = ssl.create_default_context(cafile=str(crt))
    good = certificate("127.0.0.1", port, timeout=5, context=trusting, allow_private=True)
    assert good.trusted and good.problem == "" and good.subject == "test.local"
    with pytest.raises(netcheck.Refused):
        certificate("127.0.0.1", port, timeout=5)


# ------------------------------------------------------------------ domain age
class Rdap(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/domain/old.example":
            body = json.dumps({"events": [{"eventAction": "registration", "eventDate": "1999-03-01T00:00:00Z"}],
                               "entities": [{"roles": ["registrar"],
                                             "vcardArray": ["vcard", [["fn", {}, "text", "Good Registrar"]]]}]})
            self.send_response(200)
        elif self.path == "/domain/moved.example":
            self.send_response(302)
            self.send_header("Location", "/domain/old.example")
            body = ""
        else:
            self.send_response(404)
            body = "{}"
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


@pytest.fixture
def rdap():
    srv = QuietServer(("127.0.0.1", 0), Rdap)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def whois():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    created = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def serve():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            q = conn.recv(1024).decode().strip()
            if q == "fresh.example":
                conn.sendall(f"Domain Name: FRESH.EXAMPLE\nRegistrar: Quick Names\nCreation Date: {created}\n".encode())
            conn.close()
    threading.Thread(target=serve, daemon=True).start()
    yield ("127.0.0.1", sock.getsockname()[1])
    sock.close()


def test_domain_age_from_rdap_then_whois(rdap, whois):
    old = domain_age("www.old.example", rdap=rdap, whois=whois)
    assert old.domain == "old.example" and old.created.year == 1999 and old.registrar == "Good Registrar"
    assert old.source == "RDAP" and old.days > 9000
    assert domain_age("moved.example", rdap=rdap, whois=whois).created.year == 1999
    fresh = domain_age("fresh.example", rdap=rdap, whois=whois)          # RDAP has nothing: WHOIS does
    assert fresh.source == "WHOIS" and fresh.days == 5 and fresh.registrar == "Quick Names"
    gone = domain_age("unknown.example", rdap=rdap, whois=whois)
    assert gone.created is None and gone.error
    down = domain_age("x.example", rdap="http://127.0.0.1:1", whois=("127.0.0.1", 1), timeout=2)
    assert down.created is None and "RDAP" in down.error and "WHOIS" in down.error


# ------------------------------------------------------------------ all of it
def test_check_adds_signs(web, rdap, whois, monkeypatch):
    rep = check(web + "/start", checks=("redirects",), allow_private=True)
    assert [h.status for h in rep.hops] == [302, 301, 200] and rep.missing
    assert not any(s.id == "redirects_away" for s in rep.signs)        # it stays on the same site
    rep = check(web + "/js", checks=("redirects",), allow_private=True)
    assert any(s.id == "script_redirect" for s in rep.signs)
    monkeypatch.setattr(netcheck, "resolve", lambda host, timeout=5: [] if "gone" in host else ["93.184.216.34"])
    rep = check("https://gone.example/", checks=("dns",))
    assert rep.addresses == [] and rep.signs[0].id == "no_dns"
    rep = check("https://fresh.example/", checks=("age",), rdap=rdap, whois=whois)
    assert rep.signs[0].id == "new_domain" and "5 days ago" in rep.signs[0].detail
    text = "\n".join(rep.lines())
    assert "registered" in text and "Quick Names" in text and "[WHOIS]" in text
    assert json.loads(json.dumps(rep.to_dict()))["domain"]["registrar"] == "Quick Names"


def test_check_reports_an_untrusted_certificate(tls_server):
    port, _ = tls_server
    rep = check(f"https://127.0.0.1:{port}/", checks=("tls",), allow_private=True, timeout=5)
    assert rep.signs[0].id == "bad_cert" and "self-signed" in rep.signs[0].detail
    assert "NOT trusted" in "\n".join(rep.lines())
    rep = check(f"https://127.0.0.1:{port}/", checks=("tls",), timeout=5)
    assert "inside your own network" in rep.errors["TLS"]


# ------------------------------------------------------------------ defanging text
def test_defanging_whole_texts():
    text = ("From: billing@paypa1-support.com\nPay at https://paypa1.com.account-verify.top/login?x=1. "
            "Server 203.0.113.9, backup evil.example.net.\nRun setup.py and read README.md, e.g. example.com.\n")
    safe = defang_text(text)
    assert "billing[@]paypa1-support[.]com" in safe and "hxxps[://]paypa1[.]com[.]account-verify[.]top/login?x=1." \
        in safe and "203.0.113[.]9," in safe and "evil[.]example[.]net." in safe
    assert "setup.py" in safe and "README.md" in safe and "e.g." in safe       # files and prose left alone
    assert refang(safe) == text
    found = extract_indicators(safe)
    assert found["urls"] == ["https://paypa1.com.account-verify.top/login?x=1"]
    assert found["emails"] == ["billing@paypa1-support.com"] and found["ips"] == ["203.0.113.9"]
    assert found["domains"] == ["paypa1-support.com", "paypa1.com.account-verify.top", "evil.example.net",
                                "example.com"]
    assert refang("someone[@]x[.]com and y(@)z[.]org") == "someone@x.com and y@z.org"


# ------------------------------------------------------------------ the screen
def fake_check(a, own=()):
    rep = NetReport(a.url, addresses=["203.0.113.5"],
                    cert=CertInfo(False, "the certificate has expired", "fake.example", "Nobody",
                                  ["fake.example"]),
                    age=DomainAge("fake.example", dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3),
                                  "Quick Names", "RDAP"))
    from hearthglyph.bench.url import Sign
    rep.signs = [Sign("bad_cert", 30, "its certificate isn't trusted: the certificate has expired"),
                 Sign("new_domain", 30, "the domain was registered 3 days ago")]
    return rep


def test_the_screen_asks_then_checks(tmp_path):
    sc = UrlScene("https://fake.example/login", own=[], store=Store("hg-net-test"), checker=fake_check)
    app = App(sc, headless=(120, 34))
    app.keymap.standard()
    app.step()
    assert sc.score == 0 and "offline" in app.snapshot()
    app.feed("ctrl+n")
    app.step()
    assert "This contacts fake.example" in app.snapshot()
    app.feed("enter")                                  # "Check it"
    assert app.wait_until(lambda: sc.net is not None, 5)
    shot = app.step()
    assert sc.score == 60 and "SUSPICIOUS" in shot and "+ network" in shot
    assert "the domain was registered 3 days ago" in shot and "DNS: 203.0.113.5" in shot
    app.feed("ctrl+y")
    app.step()
    assert "Network checks:" in app.clipboard and "With the network checks: 60/100" in app.clipboard
    sc.input.value = "https://other.example/"
    app.feed("enter")
    app.step()
    assert sc.net is None and sc.score == 0                       # a new URL starts offline again
    app.feed("ctrl+n", "escape")                                  # changed our mind: esc means no
    app.step()
    assert app.scene is sc and sc.net is None and not sc.net_busy


# ------------------------------------------------------------------ the command line
def test_cli_defang_refang_indicators_and_network(tmp_path, capsys, web):
    f = tmp_path / "mail.txt"
    f.write_text("From: a@evil.example.com\nGo to https://evil.example.com/x now.\n", "utf-8")
    assert main(["url", str(f), "--defang"]) == 0
    out = capsys.readouterr().out
    assert out == "From: a[@]evil[.]example[.]com\nGo to hxxps[://]evil[.]example[.]com/x now.\n"
    g = tmp_path / "safe.txt"
    g.write_text(out, "utf-8")
    assert main(["url", str(g), "--refang"]) == 0
    assert capsys.readouterr().out == f.read_text("utf-8")
    assert main(["url", str(f), "--indicators", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["emails"] == ["a@evil.example.com"]
    assert main(["url", str(f), "--indicators"]) == 0
    assert "urls:\n  hxxps[://]evil[.]example[.]com/x" in capsys.readouterr().out
    assert main(["url", web + "/start", "--network", "--allow-private"]) == 0
    out = capsys.readouterr().out
    assert "Network checks:" in out and "→ hxxp[://]127[.]0[.]0[.]1" in out and "With the network checks" in out
    assert main(["url", web + "/start", "--network", "--allow-private", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [h["status"] for h in data["network"]["redirects"]] == [302, 301, 200]
    with pytest.raises(SystemExit):
        main(["url", str(f), "--network"])
    assert assess(web + "/start").ip == "127.0.0.1"
