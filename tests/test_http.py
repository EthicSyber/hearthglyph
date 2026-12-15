"""hearthglyph http: the request format, curl in and out, sending (against a local server only),
the screen and the command line."""
from __future__ import annotations

import http.server
import json
import shutil
import socketserver
import ssl
import subprocess
import sys
import threading

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import http as hhttp
from hearthglyph.bench.http import (HttpError, Request, from_curl, parse_request, parse_requests, pretty_body, send,
                                    to_curl, variables)
from hearthglyph.bench.http_ui import HttpScene, _block_at
from hearthglyph.term import App, Store


class Echo(http.server.BaseHTTPRequestHandler):
    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        if self.path.startswith("/r"):
            self.send_response(302)
            self.send_header("Location", "/echo?from=r")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/see-other":
            self.send_response(303)
            self.send_header("Location", "/echo")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/missing":
            out, ctype, status = b"not here", "text/plain", 404
        elif self.path == "/bin":
            out, ctype, status = bytes(range(256)), "application/octet-stream", 200
        elif self.path == "/latin":
            out, ctype, status = "café".encode("latin-1"), "text/plain; charset=latin-1", 200
        else:
            out = json.dumps({"method": self.command, "path": self.path, "body": body.decode("utf-8", "replace"),
                              "auth": self.headers.get("Authorization"), "agent": self.headers.get("User-Agent"),
                              "type": self.headers.get("Content-Type")}).encode()
            ctype, status = "application/json", 201 if self.command == "POST" else 200
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(out)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _go

    def log_message(self, *a):
        pass


class Quiet(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


@pytest.fixture
def server():
    srv = Quiet(("127.0.0.1", 0), Echo)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


FILE = """@host = {base}
@token = abc
# a comment before anything

### List
GET {{{{host}}}}/echo?x=1
Authorization: Bearer {{{{token}}}}

### Make
POST {{{{host}}}}/echo
Content-Type: application/json

{{"name": "kindle"}}

### Redirect
{{{{host}}}}/r
"""


# ------------------------------------------------------------------ the text form
def test_parsing_requests_and_values():
    text = FILE.format(base="http://example.test")
    assert variables(text) == {"host": "http://example.test", "token": "abc"}
    a, b, c = parse_requests(text)
    assert (a.name, a.method, a.url) == ("List", "GET", "http://example.test/echo?x=1")
    assert a.header("authorization") == "Bearer abc" and a.body == b""
    assert (b.method, b.body, b.header("Content-Type")) == ("POST", b'{"name": "kindle"}', "application/json")
    assert (c.method, c.url) == ("GET", "http://example.test/r")
    assert parse_requests(a.text())[0].url == a.url
    r = parse_request("POST https://x.test/a HTTP/1.1\n?b=1\n&c=2\nX-One: 1\n// skipped\n\nline one\nline two")
    assert r.url == "https://x.test/a?b=1&c=2" and r.headers == [("X-One", "1")] and r.body == b"line one\nline two"
    assert parse_request("example.test/x").url == "http://example.test/x"
    assert parse_request("# @name named\nGET https://x.test/").name == "named"
    assert variables("@a = 1\n@b = {{a}}2") == {"a": "1", "b": "12"}


@pytest.mark.parametrize("text,words", [
    ("", "no request"), ("# only a comment", "no request"), ("GET", "has no URL"),
    ("GET https://x.test/a b", "should be METHOD URL"), ("GET /relative", "isn't a full"),
    ("GET https://x.test/\nnot a header", "isn't a header"), ("GET {{missing}}/x", "isn't set"),
])
def test_requests_that_cant_be_read(text, words):
    with pytest.raises(HttpError, match=words):
        parse_request(text)


def test_curl_in_and_out():
    r = from_curl("curl -s -X PUT -H 'Content-Type: application/json' -H 'X-A: 1' --data-raw '{\"a\": 1}' "
                  "-L -k --max-time 5 https://api.test/items/1")
    assert (r.method, r.url, r.body, r.follow, r.verify, r.timeout) == \
        ("PUT", "https://api.test/items/1", b'{"a": 1}', True, False, 5.0)
    assert r.headers == [("Content-Type", "application/json"), ("X-A", "1")]
    back = from_curl(to_curl(r))
    assert (back.method, back.url, back.headers, back.body, back.follow, back.verify) == \
        (r.method, r.url, r.headers, r.body, r.follow, r.verify)
    g = from_curl("curl -u me:pw -G -d q=1 --data-urlencode 'x=a b' api.test/s")
    assert g.url == "http://api.test/s?q=1&x=a%20b" and g.header("Authorization") == "Basic bWU6cHc="
    assert from_curl("curl -d a=1 https://x.test").header("content-type") == "application/x-www-form-urlencoded"
    assert from_curl("curl -d a=1 https://x.test").method == "POST"
    j = from_curl("curl --json '{\"x\":1}' https://x.test")
    assert j.header("Accept") == "application/json" and j.method == "POST"
    assert from_curl("curl -I https://x.test").method == "HEAD"
    assert from_curl("curl \\\n  -A bot \\\n  https://x.test").header("user-agent") == "bot"
    for bad in ["wget https://x", "curl -s", "curl 'unclosed"]:
        with pytest.raises(HttpError):
            from_curl(bad)


# ------------------------------------------------------------------ sending
def test_sending_and_timing(server):
    a, b, c = parse_requests(FILE.format(base=server))
    r = send(a)
    assert r.status == 200 and r.ok and r.json()["auth"] == "Bearer abc" and r.json()["path"] == "/echo?x=1"
    assert r.json()["agent"] == "hearthglyph-http/1" and r.ip == "127.0.0.1" and r.version == "HTTP/1.0"
    assert {"dns", "connect", "wait", "download", "total"} <= set(r.timing) and r.timing["total"] > 0
    assert r.is_json and pretty_body(r).startswith("{\n  ")
    r = send(b)
    assert r.status == 201 and r.json()["body"] == '{"name": "kindle"}' and r.json()["type"] == "application/json"
    r = send(c)
    assert r.status == 200 and r.redirects == [(302, server + "/echo?from=r")] and r.url.endswith("from=r")
    c.follow = False
    r = send(c)
    assert r.status == 302 and r.header("location") == "/echo?from=r"
    r = send(Request("POST", server + "/see-other", body=b"x"))
    assert r.json()["method"] == "GET" and r.json()["body"] == ""          # 303 turns into a GET


def test_bodies_of_every_kind(server, monkeypatch):
    r = send(Request("GET", server + "/missing"))
    assert r.status == 404 and not r.ok and r.text == "not here" and not r.is_json
    with pytest.raises(HttpError, match="isn't JSON"):
        r.json()
    assert send(Request("GET", server + "/bin")).body == bytes(range(256))
    assert send(Request("GET", server + "/latin")).text == "café"
    assert send(Request("HEAD", server + "/echo")).body == b""
    monkeypatch.setattr(hhttp, "MAX_BODY", 10)
    r = send(Request("GET", server + "/bin"))
    assert r.truncated and len(r.body) == 10


def test_failures_say_why():
    with pytest.raises(HttpError, match="couldn't find"):
        send(Request("GET", "http://no-such-name.invalid/"))
    with pytest.raises(HttpError, match="couldn't connect"):
        send(Request("GET", "http://127.0.0.1:1/", timeout=3))
    with pytest.raises(HttpError, match="only http and https"):
        send(Request("GET", "ftp://x.test/"))


@pytest.fixture(scope="module")
def tls_server(tmp_path_factory):
    if not shutil.which("openssl") or sys.platform == "win32":
        pytest.skip("needs the openssl command to make a test certificate")
    d = tmp_path_factory.mktemp("tls")
    key, crt = d / "key.pem", d / "crt.pem"
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out",
                        str(crt), "-days", "2", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:127.0.0.1"], capture_output=True)
    if r.returncode:
        pytest.skip("openssl couldn't make a test certificate")
    srv = Quiet(("127.0.0.1", 0), Echo)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"https://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_https_checks_certificates_unless_told_not_to(tls_server):
    with pytest.raises(HttpError, match="isn't trusted"):
        send(Request("GET", tls_server + "/echo", timeout=5))
    r = send(Request("GET", tls_server + "/echo", verify=False, timeout=5))
    assert r.status == 200 and r.tls.startswith("TLS") and "tls" in r.timing


# ------------------------------------------------------------------ the screen
def test_block_under_the_cursor():
    text = "@a = 1\n\n### One\nGET https://x.test/1\n\n### Two\nGET https://x.test/2\nX: y\n"
    assert _block_at(text, 3) == ("GET https://x.test/1\n", "One")
    assert _block_at(text, 7)[1] == "Two" and "https://x.test/2" in _block_at(text, 7)[0]
    assert _block_at(text, 5)[1] == "Two"                            # on the ### line itself


@pytest.fixture
def store():
    return Store("hg-http-test")


def screen(text, store, size=(120, 30)):
    sc = HttpScene(text, store=store)
    app = App(sc, headless=size)
    app.keymap.standard()
    app.step()
    return app, sc


def wait(app, sc):
    assert app.wait_until(lambda: not sc.busy, 10)
    return app.step()


def test_the_screen_sends_the_request_under_the_cursor(server, store):
    app, sc = screen(FILE.format(base=server), store)
    assert "ctrl+r sends the request the cursor is in" in app.snapshot()
    sc.editor.goto(9, 0)                                             # inside "Make"
    app.feed("ctrl+r")
    shot = wait(app, sc)
    assert sc.response.status == 201 and "201 Created" in shot and '"name": "kindle"' in shot
    assert "dns" in shot and "wait" in shot and "[body]" in shot
    app.feed("tab", "h")
    shot = app.step()
    assert "Content-Type: application/json" in shot and "[headers]" in shot
    app.feed("b")
    assert '"method": "POST"' in app.step()
    app.feed("tab")
    sc.editor.goto(16, 0)                                            # "Redirect"
    app.feed("ctrl+r")
    shot = wait(app, sc)
    assert "1 redirects" in shot and sc.response.url.endswith("from=r")
    app.feed("ctrl+l", "ctrl+r")                                     # stop following redirects
    shot = wait(app, sc)
    assert sc.response.status == 302 and "no redirects" in shot


def test_the_screen_shows_errors_curl_and_history(server, store):
    app, sc = screen("GET {{nope}}/x", store)
    app.feed("ctrl+r")
    assert "isn't set" in app.step()
    sc.editor.text = f"GET {server}/missing"
    app.feed("ctrl+r")
    shot = wait(app, sc)
    assert "404" in shot and "not here" in shot
    app.feed("ctrl+t")
    app.step()
    assert app.clipboard == f"curl -L {server}/missing"
    app.feed("ctrl+u", *f"curl -X DELETE {server}/echo", "enter")
    app.step()
    assert "### from curl" in sc.editor.text and sc.editor.text.rstrip().endswith(f"DELETE {server}/echo")
    app.feed("ctrl+r")
    wait(app, sc)
    assert sc.response.json()["method"] == "DELETE"
    sc.editor.text = "GET http://127.0.0.1:1/"
    app.feed("ctrl+r")
    assert "couldn't connect" in wait(app, sc)
    app.feed("ctrl+g")
    shot = app.step()
    assert type(app.scene).__name__ == "CommandPalette" and "DELETE" in shot and "127.0.0.1:1" in shot
    app.feed("escape", "ctrl+b")
    app.step()
    assert not sc.verify and "NO CERT CHECKS" in app.snapshot()


def test_saving_and_opening_http_files(server, store, tmp_path):
    app, sc = screen(f"GET {server}/echo", store)
    path = tmp_path / "api.http"
    sc.path = path
    app.feed("ctrl+s")
    app.step()
    assert path.read_text("utf-8") == f"GET {server}/echo" and not sc.dirty
    app.feed("end", *"?q=1")
    app.step()
    assert sc.dirty and "api.http *" in app.snapshot()
    app.feed("ctrl+s")
    app.step()
    assert path.read_text("utf-8").endswith("?q=1")


# ------------------------------------------------------------------ the command line
def test_cli_send(server, tmp_path, capsys):
    f = tmp_path / "api.http"
    f.write_text(FILE.format(base=server), "utf-8")
    assert main(["http", str(f), "--send"]) == 0
    assert json.loads(capsys.readouterr().out)["auth"] == "Bearer abc"
    assert main(["http", str(f), "--send", "--pick", "make", "--include"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("HTTP/1.0 201 Created") and '"method": "POST"' in out
    assert main(["http", server + "/missing", "--send"]) == 2
    assert capsys.readouterr().out.strip() == "not here"
    assert main(["http", server + "/echo", "--send", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == 200 and data["body"]["method"] == "GET" and "total" in data["timing_ms"]
    assert main(["http", "http://127.0.0.1:1/", "--send"]) == 1
    assert "couldn't connect" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["http", str(f), "--send", "--pick", "nope"])
    with pytest.raises(SystemExit):
        main(["http", "--send"])
