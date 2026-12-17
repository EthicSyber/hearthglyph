"""The sockets workbench: talking by hand, listening, and the transcript, all on localhost."""
from __future__ import annotations

import json
import shutil
import socket
import ssl
import subprocess
import threading
import time

import pytest

from hearthglyph.bench.sockets import (Connection, Listener, SocketError, Transcript, hexdump, parse_input,
                                       printable, talk)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App


def _until(fn, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


# ----------------------------------------------------------------- input
def test_what_you_type():
    assert parse_input(r"GET / HTTP/1.0\r\n", ending="CRLF") == b"GET / HTTP/1.0\r\n\r\n"
    assert parse_input(r"a\tb\x00c\\d\e", ending="none") == b"a\tb\x00c\\d\x1b"
    assert parse_input(r"half \x4 escape") == b"half \\x4 escape"
    assert parse_input("48 65 6c 6c 6f", as_hex=True) == b"Hello"
    assert parse_input("0x48:0x69", as_hex=True, ending="LF") == b"Hi\n"
    assert parse_input("héllo") == "héllo".encode()
    with pytest.raises(HearthValueError, match="isn't hex"):
        parse_input("4g", as_hex=True)


def test_showing_bytes():
    assert printable(b"ok\r\n\x1b[1m\xff") == "ok\\r\n\\x1b[1m\\xff"
    assert hexdump(b"Hello, world!\x00\x01\x02\x03\x04")[0] == \
        "00000000  48 65 6c 6c 6f 2c 20 77 6f 72 6c 64 21 00 01 02  Hello, world!..."
    assert hexdump(b"Hi")[0].endswith("  Hi")


def test_the_transcript(tmp_path):
    t = Transcript()
    t.add("note", note="connected")
    t.add("out", b"PING\r\n")
    t.add("in", b"PONG\r\nmore\r\n", peer="1 127.0.0.1:5")
    assert t.text() == "· connected\n→ PING\\r\n← 1 127.0.0.1:5 PONG\\r\n                more\\r\n"
    assert t.bytes_in == 12 and t.bytes_out == 6 and t.received() == b"PONG\r\nmore\r\n"
    assert "00000000  50 49 4e 47" in t.text("hex")
    t.save(tmp_path / "t.json")
    assert json.loads((tmp_path / "t.json").read_text("utf-8"))[1]["hex"] == b"PING\r\n".hex()
    t.save(tmp_path / "t.bin")
    assert (tmp_path / "t.bin").read_bytes() == b"PONG\r\nmore\r\n"
    t.save(tmp_path / "t.txt")
    assert "→ PING" in (tmp_path / "t.txt").read_text("utf-8")
    with pytest.raises(SocketError, match="couldn't save"):
        t.save(tmp_path / "missing" / "t.txt")


# --------------------------------------------------------------- talking
def test_talking_to_a_listener():
    with Listener(0, echo=True) as ear:
        assert "this computer only" in ear.transcript.text()
        c = Connection("127.0.0.1", ear.port).open()
        try:
            c.send(b"hello\n")
            assert _until(lambda: c.transcript.received() == b"hello\n")
            assert ear.current and ear.transcript.received(ear.current) == b"hello\n"
            ear.send(b"and you\n")
            assert _until(lambda: c.transcript.received() == b"hello\nand you\n")
        finally:
            c.close()
        assert _until(lambda: "hung up" in ear.transcript.text())
        assert not ear.peers and ear.current is None
    text = c.transcript.text()
    assert text.startswith("· connected to 127.0.0.1:") and text.endswith("· closed\n")
    assert "the other side closed" not in text                  # hanging up yourself isn't them


def test_the_other_side_hanging_up():
    with Listener(0) as ear:
        c = Connection("127.0.0.1", ear.port).open()
        assert _until(lambda: ear.current is not None)
        ear.kick()
        assert _until(lambda: not c.open_)
        assert "the other side closed the connection" in c.transcript.text()
        with pytest.raises(SocketError, match="not connected"):
            c.send(b"x")


def test_several_peers():
    with Listener(0) as ear:
        a = Connection("127.0.0.1", ear.port).open()
        assert _until(lambda: len(ear.peers) == 1)
        b = Connection("127.0.0.1", ear.port).open()
        assert _until(lambda: len(ear.peers) == 2)
        first, second = list(ear.peers)
        assert ear.current == second and first.startswith("1 ") and second.startswith("2 ")
        ear.send(b"to the first\n", first)
        assert _until(lambda: a.transcript.received() == b"to the first\n")
        assert b.transcript.received() == b""
        a.close()
        b.close()


def test_udp():
    with Listener(0, proto="udp", echo=True) as ear:
        c = Connection("127.0.0.1", ear.port, "udp").open()
        try:
            c.send(b"ping")
            assert _until(lambda: c.transcript.received() == b"ping")
            assert "UDP has no connections" in c.transcript.text()
        finally:
            c.close()


def test_listening_for_a_banner():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()

    def serve():
        conn, _ = srv.accept()
        conn.sendall(b"SSH-2.0-OpenSSH_9.9\r\n")
        data = conn.recv(100)
        conn.sendall(b"you said " + data)
        time.sleep(0.2)
        conn.close()
    threading.Thread(target=serve, daemon=True).start()
    t = talk("127.0.0.1", srv.getsockname()[1], [b"hi\n"], wait=0.3)
    srv.close()
    assert t.received() == b"SSH-2.0-OpenSSH_9.9\r\nyou said hi\n"


@pytest.mark.parametrize("host, port, problem", [
    ("127.0.0.1", 1, "refused the connection"),
    ("no-such-host.invalid", 80, "no such host"),
])
def test_connections_that_fail(host, port, problem):
    with pytest.raises(SocketError, match=problem):
        Connection(host, port, timeout=6).open()            # Windows takes a while to refuse


def test_bad_settings():
    with pytest.raises(HearthValueError, match="isn't 1 to 65535"):
        Connection("x", 70000)
    with pytest.raises(HearthValueError, match="protocol"):
        Connection("x", 80, "sctp")
    with Listener(0) as ear:
        with pytest.raises(SocketError, match="couldn't listen"):
            Listener(ear.port).start()


@pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl to make a certificate")
def test_tls(tmp_path):
    r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(tmp_path / "k.pem"),
                        "-out", str(tmp_path / "c.pem"), "-days", "2", "-subj", "/CN=localhost"],
                       capture_output=True, timeout=60)
    if r.returncode:
        pytest.skip("openssl couldn't make a certificate")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()

    def serve():
        for _ in range(2):
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            try:
                s = ctx.wrap_socket(conn, server_side=True)
                s.sendall(b"220 ready\r\n")
                time.sleep(0.3)
                s.close()
            except (ssl.SSLError, OSError):
                conn.close()
    threading.Thread(target=serve, daemon=True).start()
    port = srv.getsockname()[1]
    with pytest.raises(SocketError, match="self-signed"):
        talk("localhost", port, proto="tls")
    t = talk("localhost", port, proto="tls", verify=False, wait=0.2)
    srv.close()
    assert t.received() == b"220 ready\r\n" and "certificate NOT checked" in t.text()


# ---------------------------------------------------------------- screen
def test_the_screen_talks():
    from hearthglyph.bench.sockets_ui import SocketScene
    with Listener(0) as ear:
        sc = SocketScene("127.0.0.1", ear.port, ending="CRLF")
        app = App(sc, headless=(100, 24))
        app.step()
        assert app.wait_until(lambda: sc.conn is not None and sc.conn.open_, 3)
        app.feed(*"EHLO me", "enter")
        app.step()
        assert _until(lambda: ear.transcript.received() == b"EHLO me\r\n")
        ear.send(b"250 hello\r\n")
        assert _until(lambda: sc.transcript.bytes_in == 11)
        shot = app.step()
        assert "→ EHLO me\\r" in shot and "← 250 hello\\r" in shot and "connected" in shot
        app.feed("f2")
        assert "45 48 4c 4f" in app.step()
        app.feed("f3", *"41 42", "enter")
        app.step()
        assert _until(lambda: ear.transcript.received().endswith(b"AB\r\n"))
        app.feed("f4")
        app.step()
        assert sc.ending == "none"
        sc.close()


def test_the_screen_listens():
    from hearthglyph.bench.sockets_ui import SocketScene
    sc = SocketScene(port=0, listen=True, ending="LF")
    app = App(sc, headless=(100, 24))
    app.step()
    assert sc.ear is not None and "nobody connected yet" in app.step()
    c = Connection("127.0.0.1", sc.ear.port).open()
    c.send(b"knock knock\n")
    assert _until(lambda: sc.transcript.bytes_in == 12)
    shot = app.step()
    assert "1 connected" in shot and "knock knock" in shot
    app.feed(*"who's there", "enter")
    app.step()
    assert _until(lambda: c.transcript.received() == b"who's there\n")
    app.feed("f8")
    app.step()
    assert _until(lambda: not c.open_)
    c.close()
    sc.close()


def test_the_screen_says_when_it_cant_connect():
    from hearthglyph.bench.sockets_ui import SocketScene
    sc = SocketScene("127.0.0.1", 1)
    app = App(sc, headless=(100, 24))
    app.step()
    assert app.wait_until(lambda: not sc.busy, 3)
    assert "refused the connection" in app.step()
    app.feed(*"hello", "enter")
    app.step()
    assert sc.transcript.bytes_out == 0


# ----------------------------------------------------------- command line
def test_the_command_line(capsys):
    from hearthglyph.__main__ import main
    with Listener(0, echo=True) as ear:
        assert main(["sockets", f"127.0.0.1:{ear.port}", "--say", r"hi\x00there", "--wait", "0.3"]) == 0
        out = capsys.readouterr().out
        assert "→ hi\\x00there" in out and "← hi\\x00there" in out
        assert main(["sockets", "127.0.0.1", str(ear.port), "--say", "AB", "--ending", "none", "--hex",
                     "--wait", "0.3"]) == 0
        assert "41 42" in capsys.readouterr().out
        assert main(["sockets", f"127.0.0.1:{ear.port}", "--say", "x", "--format", "json", "--wait", "0.3"]) == 0
        assert any(c["way"] == "in" for c in json.loads(capsys.readouterr().out))
    with pytest.raises(SystemExit):
        main(["sockets", "nowhere"])
    with pytest.raises(SystemExit):
        main(["sockets", "--listen", "8080", "--tls"])
