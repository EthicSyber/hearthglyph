"""What's running on a port: patterns, questions, Windows' greeting, TLS, and services that behave badly."""
import json
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time

import pytest
from test_portscan import PretendDialler

from hearthglyph.bench import services
from hearthglyph.bench.portscan import PortScanner, parse_spec, scan_ports
from hearthglyph.bench.scan import Host, Scan
from hearthglyph.bench.services import (LEFT_ALONE, Book, Certificate, Product, Service, ServiceError, identify, load_book,
                                        windows_greeting)
from hearthglyph.errors import StorageError


class Server:
    """A pretend service here: ``talk(conn)`` is called for each connection."""

    def __init__(self, talk):
        self.talk, self.seen = talk, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            with conn:
                self.talk(self, conn)
        except OSError:
            pass

    def hear(self, conn):
        data = conn.recv(4096)
        self.seen.append(data)
        return data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.sock.close()


def greets(data):
    def talk(server, conn):
        conn.sendall(data)
        server.hear(conn)
    return Server(talk)


def web(head, body=b"", needs=b"GET / HTTP/1.1"):
    def talk(server, conn):
        if server.hear(conn).startswith(needs):
            conn.sendall(b"HTTP/1.1 200 OK\r\n" + head + b"\r\n\r\n" + body)
    return Server(talk)


# ---------------------------------------------------------------------- patterns
@pytest.mark.parametrize("part, said, service, text, cpe", [
    ("greeting", "SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13.5\r\n", "ssh", "OpenSSH 9.6p1 (Ubuntu-3ubuntu13.5)", "openbsd:openssh"),
    ("greeting", "SSH-2.0-OpenSSH_9.9\r\n", "ssh", "OpenSSH 9.9", "openbsd:openssh"),
    ("greeting", "SSH-2.0-OpenSSH_for_Windows_9.5\r\n", "ssh", "OpenSSH 9.5 (Windows)", "openbsd:openssh"),
    ("greeting", "SSH-2.0-dropbear_2022.83\r\n", "ssh", "Dropbear 2022.83", "dropbear_ssh_project:dropbear_ssh"),
    ("greeting", "SSH-2.0-Something\r\n", "ssh", "", ""),
    ("greeting", "220 (vsFTPd 3.0.5)\r\n", "ftp", "vsftpd 3.0.5", "vsftpd_project:vsftpd"),
    ("greeting", "220 mail.home ESMTP Postfix (Ubuntu)\r\n", "smtp", "Postfix (Ubuntu)", "postfix:postfix"),
    ("greeting", "220 mail.home ESMTP Exim 4.97 Mon, 28 Dec\r\n", "smtp", "Exim 4.97", "exim:exim"),
    ("greeting", "* OK [CAPABILITY IMAP4rev1] Dovecot (Ubuntu) ready.\r\n", "mail", "Dovecot (Ubuntu)", "dovecot:dovecot"),
    ("greeting", "n\0\0\0\n5.5.5-10.11.14-MariaDB-0ubuntu0.24.04.1\0", "mysql", "MariaDB 10.11.14 (0ubuntu0.24.04.1)", "mariadb:mariadb"),
    ("greeting", "J\0\0\0\n8.0.36-0ubuntu0.22.04.1\0", "mysql", "MySQL 8.0.36 (0ubuntu0.22.04.1)", "oracle:mysql"),
    ("greeting", "RFB 003.008\n", "vnc", "", ""),
    ("greeting", "\xff\xfd\x18", "telnet", "", ""),
    ("redis", "$99\r\n# Server\r\nredis_version:7.0.15\r\n", "redis", "Redis 7.0.15", "redis:redis"),
    ("redis", "-NOAUTH Authentication required.\r\n", "redis", "Redis", "redis:redis"),
    ("memcached", "VERSION 1.6.24\r\n", "memcached", "memcached 1.6.24", "memcached:memcached"),
    ("postgres", "S", "postgres", "PostgreSQL", "postgresql:postgresql"),
    ("mongodb", "xx\x02version\0\x06\0\0\x007.0.5\0\x02git", "mongodb", "MongoDB 7.0.5", "mongodb:mongodb"),
    ("server", "Apache/2.4.58 (Ubuntu)", "http", "Apache 2.4.58 (Ubuntu)", "apache:http_server"),
    ("server", "Apache", "http", "Apache", "apache:http_server"),
    ("server", "Microsoft-IIS/10.0", "http", "Microsoft IIS 10.0 (Windows)", "microsoft:internet_information_services"),
    ("server", "Jetty(9.4.51.v20230217)", "http", "Jetty 9.4.51", "eclipse:jetty"),
    ("server", "CUPS/2.4 IPP/2.1", "ipp", "CUPS 2.4", "openprinting:cups"),
    ("page", '{"version" : {"number" : "8.11.0"}, "tagline" : "You Know, for Search"}', "elasticsearch", "Elasticsearch 8.11.0", "elastic:elasticsearch"),
])
def test_what_services_say(part, said, service, text, cpe):
    got = load_book().read({part: said}, Service())
    assert len(got.products) == bool(text)
    assert (got.service, got.text, got.products[0].cpe if got.products else "") == (service, text, cpe)


def test_several_products_in_one_answer():
    got = load_book().read({"server": "Apache/2.4.57 (Debian) OpenSSL/3.0.11", "powered": "PHP/8.2.7"}, Service())
    assert [p.text for p in got.products] == ["Apache 2.4.57 (Debian)", "OpenSSL 3.0.11", "PHP 8.2.7"] and got.service == "http"


def test_a_name_cant_steer_the_terminal():
    got = load_book().read({"greeting": "SSH-2.0-OpenSSH_9.6 \x1b[31mred\x1b[0m" + "x" * 500}, Service())
    assert "\x1b" not in got.text and len(got.text) < 100


def test_patterns_of_your_own(tmp_path):
    mine = tmp_path / "mine.json"
    mine.write_text(json.dumps({"asks": [{"name": "kettle", "ports": [7777], "send": "HOW HOT?\r\n"}],
                                "patterns": [{"from": "kettle", "match": "^HOT ([\\d.]+)", "service": "kettle", "name": "Kettle", "version": "$1"},
                                             {"from": "greeting", "match": "^SSH-", "service": "my-ssh"}]}), encoding="utf-8")
    book = load_book(mine)
    assert book.asks[7777] == ("kettle", b"HOW HOT?\r\n") and 6379 in book.asks
    assert book.read({"kettle": "HOT 98.6"}, Service()).text == "Kettle 98.6"
    got = book.read({"greeting": "SSH-2.0-OpenSSH_9.9"}, Service())
    assert got.service == "my-ssh" and got.text == "OpenSSH 9.9"                   # yours first, and the rest still help
    with pytest.raises(StorageError):
        load_book(tmp_path / "gone.json")
    mine.write_text("{", encoding="utf-8")
    with pytest.raises(ServiceError, match="isn't valid JSON"):
        load_book(mine)


@pytest.mark.parametrize("data, problem", [
    ([], "should look like"), ({"asks": [{"name": "x"}]}, "needs a name"), ({"asks": [{"name": "x", "ports": [1]}]}, "something to send"),
    ({"asks": [{"name": "x", "ports": [1], "hex": "zz"}]}, "something to send"), ({"asks": [{"name": "x", "ports": [1], "send": ""}]}, "1 to 1024"),
    ({"asks": [{"name": "x", "ports": ["1"], "send": "a"}]}, "isn't a port"),
    ({"asks": [{"name": "x", "ports": [9100], "send": "a"}]}, "nothing is sent to port 9100"),
    ({"patterns": [{"from": "greeting", "match": "x"}]}, "needs from"),
    ({"patterns": [{"from": "nobody", "match": "x", "service": "x"}]}, "no part of an answer"),
    ({"patterns": [{"from": "greeting", "match": "(", "service": "x"}]}, "pattern 1"),
    ({"patterns": [{"from": "greeting", "match": "x", "service": "x", "version": "$1"}]}, "wants group 1"),
    ({"patterns": [{"from": "greeting", "match": "x", "service": "x", "colour": "red"}]}, "'colour'")])
def test_patterns_that_are_wrong(data, problem):
    with pytest.raises(ServiceError, match=problem.replace("$", r"\$")):
        Book().add(data)


# ---------------------------------------------------------------------- asking
def test_one_that_greets():
    with greets(b"SSH-2.0-OpenSSH_9.6p1 Debian-4\r\n") as s:
        got = identify("127.0.0.1", s.port)
        assert got.service == "ssh" and got.text == "OpenSSH 9.6p1 (Debian-4)" and got.said == "SSH-2.0-OpenSSH_9.6p1 Debian-4"
        assert not any(s.seen)                                                    # and it was sent nothing


def test_one_that_waits_to_be_asked():
    with web(b"Server: nginx/1.24.0 (Ubuntu)", b"<html><TITLE lang=en>My &amp;\n NAS</title>") as s:
        got = identify("127.0.0.1", s.port)
        assert (got.service, got.text, got.title) == ("http", "nginx 1.24.0 (Ubuntu)", "My & NAS")
        assert b"User-Agent: hearthglyph" in s.seen[0]


def test_a_question_of_its_own():
    book = load_book().add({"asks": [{"name": "kettle", "ports": [1], "send": "?"}], "patterns": []})
    with Server(lambda server, conn: conn.sendall(b"redis_version:9.9") if server.hear(conn) == b"INFO server\r\n" else None) as s:
        book.asks[s.port] = book.asks[6379]
        got = identify("127.0.0.1", s.port, book=book)
        assert got.text == "Redis 9.9" and len(s.seen) == 1


def test_left_alone(monkeypatch):
    monkeypatch.setattr(services.socket, "create_connection", lambda *a, **k: pytest.fail("connected"))
    for port in (9100, 515, 502):
        assert port in LEFT_ALONE and "left alone" in identify("127.0.0.1", port).note


def test_ones_that_behave_badly():
    def drip(server, conn):
        while True:
            conn.sendall(b"a")
            time.sleep(0.02)

    def flood(server, conn):
        while True:
            conn.sendall(b"\xf0" * 65536)
    for talk in (drip, flood, lambda server, conn: None):
        with Server(talk) as s:
            start = time.monotonic()
            got = identify("127.0.0.1", s.port, timeout=0.3)
            assert got.service == "" and time.monotonic() - start < 6
    gone = socket.socket()
    gone.bind(("127.0.0.1", 0))
    port = gone.getsockname()[1]
    gone.close()
    assert identify("127.0.0.1", port, timeout=0.3).text == ""


# ---------------------------------------------------------------------- Windows
def challenge(name="OMEN", build=26100):
    info = struct.pack("<HH", 2, 8) + "HOME".encode("utf-16-le") + struct.pack("<HH", 1, len(name) * 2) + name.encode("utf-16-le") + bytes(4)
    head = b"NTLMSSP\0" + struct.pack("<IHHI", 2, 0, 0, 56) + bytes(4 + 8 + 8) + struct.pack("<HHI", len(info), len(info), 56)
    return head + struct.pack("<BBHI", 10, 0, build, 0x0F000000) + info


def test_windows_greeting():
    data = challenge()
    assert windows_greeting(b"wrapped" + data) == ("OMEN", "Windows 10.0, build 26100")
    assert windows_greeting(challenge(build=0)) == ("OMEN", "") and windows_greeting(b"") is None
    for cut in range(len(data)):
        windows_greeting(data[:cut])                                              # cut short anywhere: no crash


def test_a_windows_file_server():
    def talk(server, conn):
        for body in (struct.pack("<HHH", 65, 1, 0x0302) + bytes(60), bytes(8) + challenge()):
            ask = server.hear(conn)
            assert ask[4:8] == b"\xfeSMB"
            answer = b"\xfeSMB" + bytes(60) + body
            conn.sendall(struct.pack("!I", len(answer)) + answer)
    with Server(talk) as s:
        got = services._smb(services._Talk("127.0.0.1", s.port, 2.0, lambda: None))
        assert (got.service, got.said, got.host, got.runs) == ("smb", "speaks SMB 3.0.2", "OMEN", "Windows 10.0, build 26100")
        assert len(s.seen) == 2 and b"NTLMSSP\0\x01" in s.seen[1]                   # the first step, and no further


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    if not shutil.which("openssl") or sys.platform == "win32":
        pytest.skip("needs the openssl command to make a test certificate")
    d = tmp_path_factory.mktemp("cert")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(d / "k.pem"), "-out", str(d / "c.pem"),
                    "-days", "20", "-subj", "/CN=OMEN"], check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(d / "c.pem", d / "k.pem")
    return ctx


def test_tls_and_remote_desktop(certificate):
    def https(server, conn):
        with certificate.wrap_socket(conn, server_side=True) as t:
            server.hear(t)
            t.sendall(b"HTTP/1.1 200 OK\r\nServer: lighttpd/1.4.74\r\n\r\n")

    def desktop(server, conn):
        server.hear(conn)
        conn.sendall(bytes.fromhex("030000130ed000000000000200080002000000"))
        certificate.wrap_socket(conn, server_side=True).close()
    with Server(https) as s:
        got = identify("127.0.0.1", s.port)
        assert got.service == "https" and got.text == "lighttpd 1.4.74"
        assert got.certificate.subject == "OMEN" and got.certificate.days_left in (19, 20) and got.certificate.tls.startswith("TLSv1")
    with Server(desktop) as s:
        got = services._rdp(services._Talk("127.0.0.1", s.port, 2.0, lambda: None))
        assert got.service == "rdp" and got.host == "OMEN"


# --------------------------------------------------------------- as part of a port scan
def pretend(address, port, turn, book=None):
    turn()
    if port == 23:
        return Service("ssh", [Product("OpenSSH", "9.6", "Ubuntu-3", "openbsd:openssh")], said="SSH-2.0-x", host="OMEN", runs="Windows 10.0, build 1")
    return Service("https", title="Lounge", said="HTTP/1.1 200 OK", certificate=Certificate("tv", "tv", days_left=-3, tls="TLSv1.2"))


def test_a_port_scan_that_asks():
    found = scan_ports(["10.0.0.1", "10.0.0.2"], "23,80,81,udp:53", 1000, dialler=PretendDialler(), identify=pretend)
    telnet, http, dns = found["10.0.0.2"].open
    assert telnet.found.text == "OpenSSH 9.6 (Ubuntu-3)" and http.found.title == "Lounge" and dns.found is None
    assert found["10.0.0.1"].remarks == []                                        # port 23 isn't telnet after all
    assert json.loads(json.dumps(found["10.0.0.1"].to_dict()))["open"][0]["found"]["products"][0]["cpe"] == "openbsd:openssh"
    scan = Scan(hosts={"10.0.0.1": Host("10.0.0.1")})
    scan.add_ports(found, "23,80")
    assert scan.hosts["10.0.0.1"].name == "OMEN" and scan.hosts["10.0.0.1"].software == "Windows 10.0, build 1"


def test_asking_keeps_the_pace_and_stops():
    start = time.monotonic()
    s = PortScanner([f"10.0.0.{n}" for n in range(1, 21)], parse_spec("23,80"), 100, 0.05, PretendDialler(), identify=pretend)
    s.run()
    assert s.finished and time.monotonic() - start > 0.7                            # 40 ports, then 40 connections
    s = PortScanner(["10.0.0.1"], parse_spec("23,80"), 1000, 0.05, PretendDialler(), identify=lambda a, p, turn: (s.stop(), turn()))
    s.run()
    assert not s.finished and s.doing == "stopped"

    def broken(address, port, turn):
        raise RuntimeError("oh")
    with pytest.raises(RuntimeError):
        scan_ports(["10.0.0.1"], "23", 1000, dialler=PretendDialler(), identify=broken)
