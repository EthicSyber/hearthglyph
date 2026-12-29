"""The library of checks that comes with it, each against a pretend service that has the problem and one that hasn't."""
import struct

import pytest
from test_checks import on, ours
from test_services import Server, web

from hearthglyph.bench import checks_library as library
from hearthglyph.bench.checks import MAX_TURNS, CheckError, Visit, choose, load_checks
from hearthglyph.bench.services import Certificate, Product

GUESTS = ["ftp-anonymous", "mqtt-open", "files-guest"]


def see(name, port, service="", timeout=1.0, **more):
    """What a check says of a service here: its words, or None."""
    found = ours(name).visit(Visit("127.0.0.1", on(port, service, **more), timeout=timeout))
    return found and found.text


def answers(*parts, first=b""):
    """A service that greets, then gives these answers one by one."""
    def talk(server, conn):
        if first:
            conn.sendall(first)
        for part in parts:
            if not server.hear(conn):
                return
            conn.sendall(part)
        server.hear(conn)
    return Server(talk)


# ---------------------------------------------------------------------- all of them
def test_guests_only_by_name():
    every = load_checks()
    assert [c.name for c in every if c.guest] == GUESTS and all(c.why and c.fix and c.title for c in every)
    assert len({c.name for c in every}) == len(every) and not any(c.guest for c in choose(every, "all"))
    assert [c.name for c in choose(every, "all,mqtt-open")][-1] == "mqtt-open" and len(choose(every, "all, mqtt-open")) == len(every) - 2
    assert choose(every, "all")[0].name == "redis-open" and choose(every, "files-guest")[0].guest
    assert {c.name for c in library.CHECKS} <= {c.name for c in every}


@pytest.mark.parametrize("name", [c.name for c in library.CHECKS])
@pytest.mark.parametrize("answer", [b"", b"\0", b"\xff" * 5, b"\0" * 200, b"\0\0\1\0\xfeSMB" + b"\xff" * 300, b"RFB 003.008\n", b"@RSYNCD: 31.0\n"])
def test_nonsense_shows_nothing(name, answer):
    c = ours(name)
    more = {"products": [Product("Jupyter")]} if name == "jupyter-open" else {"certificate": Certificate("nas")} if name == "old-tls" else {}
    with Server(lambda server, conn: [conn.sendall(answer) or server.hear(conn) for _ in range(3)]) as s:
        assert c.visit(Visit("127.0.0.1", on(s.port, "smtp" if "mail" in name else "x", said="220 x", **more), timeout=0.05)) is None


def test_a_conversation_has_limits():
    with Server(lambda server, conn: [conn.sendall(b"ok") for _ in iter(lambda: conn.recv(9000), b"")]) as s:
        with Visit("127.0.0.1", on(s.port, "x"), timeout=1).open() as line:
            with pytest.raises(CheckError, match="too much"):
                line.send(bytes(2000))
            for _ in range(MAX_TURNS):
                assert line.send(b"x")
            with pytest.raises(CheckError, match="in one conversation"):
                line.send(b"x")
    with pytest.raises(CheckError, match="nothing is sent to port 9100"):
        with Visit("127.0.0.1", on(9100)).open():
            pass


# ---------------------------------------------------------------------- from checks.json
@pytest.mark.parametrize("name, service, head, page, path, says", [
    ("elasticsearch-open", "elasticsearch", b"A: b", b'{"tagline" : "You Know, for Search"}', b"/", "without a login"),
    ("docker-open", "docker", b"A: b", b'{"ApiVersion":"1.45"}', b"/version", "takes orders"),
    ("web-login", "http", b'WWW-Authenticate: Basic realm="router"', b"", b"/", "asks for a name and password"),
    ("web-login", "http", b"A: b", b"<form><input id=p type='password'>", b"/", "password box"),
    ("web-login", "http", b"A: b", b"<p>WWW-Authenticate: Basic</p>", b"/", None),
    ("git-folder", "http", b"A: b", b"ref: refs/heads/main\n", b"/.git/HEAD", "open to everyone"),
    ("git-folder", "http", b"A: b", b"<html>ref: refs/heads/main", b"/.git/HEAD", None),
    ("server-status", "http", b"A: b", b"<title>Apache Status</title><h1>Apache Server Status for x", b"/server-status", "who is asking"),
    ("jupyter-open", "http", b"A: b", b'{"connections": 0, "kernels": 0}', b"/api/status", "without a password"),
    ("jupyter-open", "http", b"A: b", b"<html>log in", b"/api/status", None)])
def test_web_pages(name, service, head, page, path, says):
    with web(head, page, needs=b"GET " + path + b" HTTP") as s:
        said = see(name, s.port, service, products=[Product("Tornado", "6.4")])
        assert (said is None) if says is None else says in said


def test_facts():
    assert see("file-list", 80, "http", title="Index of /files") == "Its front page is a list of files: Index of /"
    assert see("file-list", 80, "http", title="My index") is None
    assert see("ssh-1", 22, "ssh", said="SSH-1.5-old") and see("ssh-1", 22, "ssh", said="SSH-2.0-new") is None


@pytest.mark.parametrize("feat, says", [(b"211-Features:\r\n UTF8\r\n211 End\r\n", True), (b"211-Features:\r\n AUTH TLS\r\n UTF8\r\n211 End\r\n", False),
                                        (b"500 what?\r\n", True), (b"530 log in first\r\n", False)])
def test_ftp_encryption(feat, says):
    with answers(feat, first=b"220 hello\r\n") as s:
        assert bool(see("ftp-unencrypted", s.port, "ftp")) == says


# ---------------------------------------------------------------------- open to anyone
def test_mongodb():
    yes = b"head\x04databases\0\x03" + b"\x02name\0admin\0" * 3 + b"\x01ok\0" + struct.pack("<d", 1)
    with answers(yes) as s:
        assert see("mongodb-open", s.port, "mongodb") == "It gave the names of its 3 databases without a login"
        assert b"listDatabases" in s.seen[0] and struct.unpack("<i", s.seen[0][:4])[0] == len(s.seen[0])
    with answers(b"\x02errmsg\0Command listDatabases requires authentication\0\x01ok\0" + bytes(8)) as s:
        assert see("mongodb-open", s.port, "mongodb") is None


@pytest.mark.parametrize("hello, ways, says", [(b"RFB 003.008\n", b"\1\1", True), (b"RFB 003.008\n", b"\2\2\x10", False), (b"RFB 003.003\n", b"\0\0\0\1", True),
                                               (b"RFB 003.003\n", b"\0\0\0\2", False), (b"RFB 003.008\n", b"\0\0\0\0\1x", False)])
def test_vnc(hello, ways, says):
    with answers(ways, first=hello) as s:
        assert bool(see("vnc-open", s.port, "vnc")) == says and len(s.seen) >= 1


def test_rsync():
    with answers(b"photos         \tPictures\nbackup         \t\n@RSYNCD: EXIT\n", first=b"@RSYNCD: 31.0 sha512\n") as s:
        assert see("rsync-list", s.port, "rsync") == "It lists photos, backup" and s.seen[0].endswith(b"#list\n")
    with answers(b"@RSYNCD: EXIT\n", first=b"@RSYNCD: 31.0\n") as s:
        assert see("rsync-list", s.port, "rsync") is None


# ---------------------------------------------------------------------- not encrypted, or badly
@pytest.mark.parametrize("hello, answer, says", [
    (b"220 mail\r\n", b"250-mail\r\n250 SIZE 100\r\n", True), (b"220 mail\r\n", b"250-mail\r\n250-STARTTLS\r\n250 SIZE\r\n", False), (b"220 mail\r\n", b"554 no\r\n", False),
    (b"+OK hi\r\n", b"+OK\r\nTOP\r\n.\r\n", True), (b"+OK hi\r\n", b"+OK\r\nSTLS\r\n.\r\n", False),
    (b"* OK hi\r\n", b"* CAPABILITY IMAP4rev1\r\na1 OK\r\n", True), (b"* OK hi\r\n", b"* CAPABILITY IMAP4rev1 LOGINDISABLED\r\na1 OK\r\n", False)])
def test_mail(hello, answer, says):
    with answers(answer, first=hello) as s:
        assert bool(see("mail-unencrypted", s.port, "smtp", said=hello.decode().strip())) == says
    assert see("mail-unencrypted", 1, "smtp", said="220 x", certificate=Certificate("nas")) is None


def server_hello(version):
    body = struct.pack("!H", version) + bytes(40)
    return struct.pack("!BHH", 22, version, len(body) + 4) + b"\2" + struct.pack("!I", len(body))[1:] + body


def test_old_tls():
    def speaks(*versions):
        def talk(server, conn):
            wanted = struct.unpack_from("!H", server.hear(conn), 9)[0]
            best = max((v for v in versions if v <= wanted), default=0)
            conn.sendall(server_hello(best) if best else b"\x15\3\1\0\2\2\x46")
        return Server(talk)
    for versions, says in (((0x300, 0x301), "SSL 3"), ((0x301, 0x303), "TLS 1.0"), ((0x301, 0x302), "TLS 1.1"), ((0x303,), None)):
        with speaks(*versions) as s:
            said = see("old-tls", s.port, "https", certificate=Certificate("nas"))
            assert (said is None) if says is None else says in said
    assert see("old-tls", 1, "http") is None                                       # no TLS there: nothing's asked


def test_smb1():
    answer = b"\xffSMB\x72" + bytes(27) + b"\x11" + b"\0\0" + bytes(40)
    with answers(struct.pack("!I", len(answer)) + answer) as s:
        assert see("old-file-sharing", s.port, "smb") == "It still speaks SMB 1" and b"NT LM 0.12" in s.seen[0]
    no = answer[:33] + b"\xff\xff" + answer[35:]
    with answers(struct.pack("!I", len(no)) + no) as s:
        assert see("old-file-sharing", s.port, "smb") is None


@pytest.mark.parametrize("answer, says", [("030000130ed000001234000200080001000000", True), ("0300000b06d00000123400", True), ("030000130ed000001234000300080005000000", False)])
def test_rdp(answer, says):
    with answers(bytes.fromhex(answer)) as s:
        assert bool(see("remote-desktop", s.port, "rdp")) == says


# ---------------------------------------------------------------------- as a guest
def test_ftp_guest():
    with answers(b"331 which\r\n", b"230 welcome\r\n", b"221 bye\r\n", first=b"220 hi\r\n") as s:
        assert see("ftp-anonymous", s.port, "ftp") == "It lets people in as anonymous"
    with answers(b"331 which\r\n", b"530 no\r\n", b"221 bye\r\n", first=b"220 hi\r\n") as s:
        assert see("ftp-anonymous", s.port, "ftp") is None


def test_mqtt():
    with answers(b"\x20\2\0\0") as s:
        assert see("mqtt-open", s.port, "mqtt")
    with answers(b"\x20\2\0\5") as s:
        assert see("mqtt-open", s.port, "mqtt") is None


def shares(*rows):
    """A list of shares as Windows writes it."""
    out = struct.pack("<IIIIII", 1, 1, 1, len(rows), 1, len(rows)) + b"".join(struct.pack("<III", 1, kind, 1) for _, kind in rows)
    for name, _ in rows:
        for text in (name + "\0", "\0"):
            data = text.encode("utf-16-le")
            out += struct.pack("<III", len(text), 0, len(text)) + data + bytes(-len(data) % 4)
    return out


class PretendNas:
    """Windows file sharing with these shares: ``open_to`` are those a guest can open, ``guests`` whether they're let in."""

    def __init__(self, rows, open_to=(), guests=True):
        self.rows, self.open_to, self.guests, self.tried = rows, open_to, guests, []

    def reply(self, command, body, status=0, tree=7):
        head = b"\xfeSMB" + struct.pack("<HHIHHIIQIIQ", 64, 1, status, command, 1, 1, 0, 0, 0, tree, 99) + bytes(16)
        return struct.pack("!I", 64 + len(body)) + head + body

    def __call__(self, server, conn):
        asks, share, calls = 0, "", 0
        while True:
            got = server.hear(conn)
            if not got:
                return
            command, body = struct.unpack_from("<H", got, 16)[0], got[68:]
            if command == 1:
                asks += 1
                challenge = b"NTLMSSP\0\2\0\0\0" + bytes(12) + b"12345678" + bytes(8) + struct.pack("<HHI", 4, 4, 48) + b"\0\0\0\0"
                conn.sendall(self.reply(1, bytes(8) + challenge, 0xC0000016) if asks == 1 else self.reply(1, bytes(8), 0 if self.guests else 0xC000006D))
            elif command == 3:
                share = body[8:].decode("utf-16-le").rsplit("\\", 1)[1]
                self.tried.append(share)
                conn.sendall(self.reply(3, bytes(16)))
            elif command == 5:
                assert struct.unpack_from("<I", got, 40)[0] == 7                 # the share it went to
                fine = share == "IPC$" or share in self.open_to
                conn.sendall(self.reply(5, bytes(88) if fine else bytes(9), 0 if fine else 0xC0000022))
            elif command == 11:
                calls += 1
                data = bytes(24) + (shares(*self.rows) if calls == 2 else b"")
                body = bytes(32) + struct.pack("<II", 112, len(data)) + bytes(8) + data
                conn.sendall(self.reply(11, bytes(9), 0x103, tree=0) + (b"" if calls == 1 else self.reply(11, body, tree=0)))
                if calls == 1:                                                     # "wait", and the answer on its own
                    conn.sendall(self.reply(11, body, tree=0))
            else:
                conn.sendall(self.reply(command, bytes(64)))


def test_file_shares():
    rows = [("photos", 0), ("private", 0), ("IPC$", 0x80000003), ("C$", 0x80000000), ("Printer", 1)]
    nas = PretendNas(rows, ["photos"])
    with Server(nas) as s:
        assert see("files-guest", s.port, "smb") == "Without a login, anyone can open photos" and nas.tried == ["IPC$", "photos", "private"]
    with Server(PretendNas(rows)) as s:
        found = ours("files-guest").visit(Visit("127.0.0.1", on(s.port, "smb")))
        assert found.severity == "note" and "not into any share" in found.text
    with Server(PretendNas(rows, ["photos"], guests=False)) as s:
        assert see("files-guest", s.port, "smb") is None


def test_lists_of_shares_that_are_wrong():
    whole = shares(("photos", 0), ("films", 0))
    assert library._share_names(whole) == ["photos", "films"]
    for n in range(len(whole) - 4):
        assert library._share_names(whole[:n]) in ([], ["photos", "films"])
    assert library._share_names(struct.pack("<IIIIII", 1, 1, 1, 0xFFFFFFFF, 1, 1) + bytes(99)) == []
    assert library._share_names(struct.pack("<IIIIII", 1, 1, 1, 1, 1, 1) + bytes(12) + b"\xff" * 24) == []
