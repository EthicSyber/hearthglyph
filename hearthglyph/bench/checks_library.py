"""The harder checks that come with ``hearthglyph scan --check``: those that need more than a line of text. Each says what
it sends. See :mod:`hearthglyph.bench.checks` for how a check is written."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import struct

from .checks import Check, Line, Visit, check
from .services import _WRAPPED, _smb2

__all__ = ["CHECKS"]


# --------------------------------------------------------------------- open to anyone
def _bson(*items: tuple[int, str, bytes]) -> bytes:
    body = b"".join(bytes([kind]) + name.encode() + b"\0" + value for kind, name, value in items) + b"\0"
    return struct.pack("<i", len(body) + 4) + body


@check("mongodb-open", "MongoDB without a login", "high", service="mongodb",
       why="Anyone on the network can read, change or delete everything in it.",
       fix="Turn on security.authorization in mongod.conf and make a user, or set net.bindIp to 127.0.0.1 if only that computer uses it.")
def mongodb_open(visit: Visit) -> "str | None":
    """Asks for the databases' names, which needs a login when logins are on."""
    ask = _bson((0x10, "listDatabases", struct.pack("<i", 1)), (0x08, "nameOnly", b"\1"), (0x02, "$db", struct.pack("<i", 6) + b"admin\0"))
    got = visit.binary(struct.pack("<iiiiIB", 21 + len(ask), 0x4847, 0, 2013, 0, 0) + ask)
    if b"\x04databases\0" not in got or b"\x01ok\0" + struct.pack("<d", 1) not in got:
        return None
    n = got.count(b"\x02name\0")
    return f"It gave the names of its {n} database{'s' if n != 1 else ''} without a login"


@check("vnc-open", "Remote desktop without a password", "high", service="vnc",
       why="Anyone on the network can see that screen, and use its mouse and keyboard.",
       fix="Set a password in the VNC server's settings, or let it take connections only from that computer and reach it over SSH.")
def vnc_open(visit: Visit) -> "str | None":
    """Says which version it speaks, and reads which ways in it offers. It goes no further, so no screen is seen."""
    with visit.open() as line:
        m = re.match(rb"RFB (\d{3})\.(\d{3})\n", line.hear())
        if m is None:
            return None
        old = (int(m.group(1)), int(m.group(2))) < (3, 7)
        got = line.send(b"RFB 003.003\n" if old else b"RFB 003.008\n")
    ways = [int.from_bytes(got[:4], "big")] if old else list(got[1:1 + got[0]]) if got else []
    return "It lets whoever connects see and use the screen" if 1 in ways else None


@check("jupyter-open", "Jupyter without a password", "high", service=["http", "https", "jupyter"],
       why="Anyone on the network can run programs on that computer through it, and read its files.",
       fix="Set a password (jupyter server password) and don't start it with an empty token. Without --ip it only answers its own computer.")
def jupyter_open(visit: Visit) -> "str | None":
    """Asks how many notebooks are running, which needs the token or password if there is one."""
    if visit.found.service != "jupyter" and not any(p.name in ("Jupyter", "Tornado") for p in visit.found.products):
        return None
    got = visit.get("/api/status")
    return "It answers whoever connects, without a password" if got and got["status"] == "200" and '"kernels"' in got["page"] else None


@check("rsync-list", "File shares listed for everyone", "low", service="rsync",
       why="Anyone on the network can see what's shared, and copy whatever has no password of its own.",
       fix="In rsyncd.conf, set list = no, and hosts allow and auth users for each share.")
def rsync_list(visit: Visit) -> "str | None":
    """Asks for the list of shares. No share is opened."""
    with visit.open() as line:
        m = re.match(rb"@RSYNCD: (\d+)(?:\.\d+)?[^\n]*\n", line.hear())
        if m is None:
            return None
        got = line.send(b"@RSYNCD: 27.0\n#list\n").decode("utf-8", "replace")
    names = [row.split("\t")[0].strip() for row in got.splitlines() if row.strip() and not row.startswith("@") and "\t" in row]
    return f"It lists {_some(names)}" if names else None


def _some(names: list[str], most: int = 5) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


# --------------------------------------------------------------------- not encrypted, or badly
@check("mail-unencrypted", "Mail without encryption", "medium", service=["smtp", "pop3", "imap", "mail"],
       why="Anyone who can watch the network can read the mail, and the password if one is asked for.",
       fix="Turn on STARTTLS in the mail server's settings and give it a certificate, or turn this port off and use the encrypted one.")
def mail_unencrypted(visit: Visit) -> "str | None":
    """Asks what the mail server can do."""
    said = visit.found.said
    if visit.found.certificate is not None:                               # it's TLS from the start
        return None
    if said.startswith("220"):
        got = visit.send("EHLO hearthglyph", wait=True)
        ok, has = re.search(rb"(?m)^250[ -]", got), re.search(rb"(?im)^250[ -]STARTTLS", got)
    elif said.startswith("+OK"):
        got = visit.send("CAPA", wait=True)
        ok, has = re.match(rb"\+OK", got), re.search(rb"(?im)^STLS\b", got)
    elif said.startswith("* OK"):
        got = visit.send("a1 CAPABILITY", wait=True)
        ok, has = re.search(rb"(?im)^\* CAPABILITY ", got), re.search(rb"(?i)\b(?:STARTTLS|LOGINDISABLED)\b", got)
    else:
        return None
    return "It can't encrypt the connection" if ok and not has else None


def _hello(version: int) -> bytes:
    """The start of a TLS conversation that goes no higher than ``version``."""
    ciphers = (0xC013, 0xC014, 0xC009, 0xC00A, 0x002F, 0x0035, 0x0033, 0x0039, 0xC012, 0x0016, 0x000A, 0x0005, 0x0004)
    body = struct.pack("!H", version) + os.urandom(32) + b"\0" + struct.pack(f"!H{len(ciphers)}H", 2 * len(ciphers), *ciphers) + b"\1\0"
    if version > 0x0300:
        extra = bytes.fromhex("000a00080006001700180019") + bytes.fromhex("000b00020100")
        body += struct.pack("!H", len(extra)) + extra
    return struct.pack("!BHH", 22, min(version, 0x0301), len(body) + 4) + b"\1" + struct.pack("!I", len(body))[1:] + body


def _agreed(data: bytes) -> int:
    """The version a TLS server chose, or 0 if it refused."""
    return struct.unpack_from("!H", data, 9)[0] if len(data) > 11 and data[0] == 22 and data[5] == 2 else 0


@check("old-tls", "Old encryption still allowed", "medium",
       why="TLS 1.1 and older have known holes, and browsers gave them up in 2020. A program can be pushed into using them.",
       fix="Set the lowest version to TLS 1.2 in its settings, or update the device.")
def old_tls(visit: Visit) -> "str | tuple[str, str] | None":
    """Starts a TLS conversation that can only be old, and reads whether it's taken up. Then hangs up."""
    if visit.found.certificate is None or visit.found.service == "rdp":
        return None
    if _agreed(visit.binary(_hello(0x0300), plain=True)) == 0x0300:
        return "high", "It still agrees to SSL 3, from 1996"
    version = _agreed(visit.binary(_hello(0x0302), plain=True))
    return {0x0301: "It still agrees to TLS 1.0, from 1999", 0x0302: "It still agrees to TLS 1.1, from 2006"}.get(version)


@check("old-file-sharing", "The oldest Windows file sharing is on", "high", service="smb",
       why="SMB 1 has no proper protection. WannaCry spread through it in 2017, and Windows no longer turns it on.",
       fix="On Windows, turn off SMB 1.0/CIFS File Sharing Support under Windows features. In Samba, set server min protocol = SMB2. "
           "On a NAS or router, look for SMB 1 in its file sharing settings.")
def old_file_sharing(visit: Visit) -> "str | None":
    """Offers to speak SMB 1, and reads whether it's taken up."""
    body = b"\0" + struct.pack("<H", 12) + b"\x02NT LM 0.12\0"
    message = b"\xffSMB\x72" + bytes(4) + b"\x18" + struct.pack("<H", 0x2801) + bytes(12) + struct.pack("<HHHH", 0, 1, 0, 1) + body
    got = visit.binary(struct.pack("!I", len(message)) + message)
    taken = len(got) > 39 and got[4:9] == b"\xffSMB\x72" and got[36] > 0 and got[37:39] != b"\xff\xff"
    return "It still speaks SMB 1" if taken else None


@check("remote-desktop", "Remote Desktop shows its sign-in screen to anyone", "medium", service="rdp",
       why="People can try passwords there, and holes in Remote Desktop can be reached before anybody signs in.",
       fix="In Windows' Remote Desktop settings, turn on Require devices to use Network Level Authentication.")
def remote_desktop(visit: Visit) -> "str | None":
    """Asks to connect without proving who's there first, and reads whether that's allowed. No screen is opened."""
    got = visit.binary(bytes.fromhex("030000130ee000000000000100080001000000"), plain=True)
    if len(got) >= 11 and got[:2] == b"\x03\0" and got[5] == 0xD0 and (len(got) < 19 or got[11] == 2):
        return "It doesn't ask who's there before opening the sign-in screen"
    return None


# ------------------------------------------------- signing in as a guest: only when named
@check("ftp-anonymous", "FTP lets anyone in", "medium", service="ftp", guest=True,
       why="Anyone on the network can read what's there, and leave files if that's allowed.",
       fix="Turn anonymous logins off (anonymous_enable=NO in vsftpd), unless the files are meant for everyone.")
def ftp_anonymous(visit: Visit) -> "str | None":
    """Signs in as anonymous, the name FTP has for strangers, and leaves."""
    with visit.open() as line:
        if not line.hear().startswith(b"220"):
            return None
        got = line.send(b"USER anonymous\r\n")
        if got.startswith(b"331"):
            got = line.send(b"PASS guest@\r\n")
        line.send(b"QUIT\r\n")
    return "It lets people in as anonymous" if got.startswith(b"230") else None


@check("mqtt-open", "MQTT without a login", "high", ports=[1883], guest=True,
       why="Anyone on the network can listen to what your devices say, and tell them what to do.",
       fix="In Mosquitto, set allow_anonymous false and a password_file. Other brokers have a setting like it.")
def mqtt_open(visit: Visit) -> "str | None":
    """Opens a session without a name or password, and closes it. Nothing is listened to or sent."""
    with visit.open() as line:
        got = line.send(bytes.fromhex("100c00044d5154540402000a0000"))
        if got[:1] == b"\x20":
            line.send(b"\xe0\0")
    return "It lets people in without a name or password" if got[:4] == b"\x20\x02\0\0" else None


def _der(tag: int, data: bytes) -> bytes:
    n = len(data)
    return bytes([tag]) + (bytes([n]) if n < 128 else b"\x82" + struct.pack("!H", n)) + data


class _Files:
    """Just enough of Windows file sharing (SMB 2) to come in as Guest, see which shares there are, and open them."""

    def __init__(self, line: Line, address: str):
        self.line, self.address = line, address
        self.number, self.session, self.tree = 0, 0, 0

    def ask(self, command: int, body: bytes) -> tuple[int, bytes]:
        """Send a message; its status and the answer's body."""
        message = bytearray(_smb2(command, self.number, body))
        struct.pack_into("<IQ", message, 4 + 36, self.tree, self.session)
        self.number += 1
        got = self.line.send(bytes(message))
        for _ in range(4):
            size = int.from_bytes(got[1:4], "big")
            if len(got) < 68 or got[4:8] != b"\xfeSMB":
                return 0xFFFFFFFF, b""
            status = struct.unpack_from("<I", got, 12)[0]
            if status != 0x103:                                          # 0x103: "wait, I'm working on it", and the answer follows
                break
            got = got[4 + size:] or self.line.hear()
        else:
            return 0xFFFFFFFF, b""
        if command == 1:
            self.session = struct.unpack_from("<Q", got, 44)[0]
        elif command == 3:
            self.tree = struct.unpack_from("<I", got, 40)[0]
        return status, got[68:4 + size]

    def sign_in(self) -> bool:
        """Come in as Guest, with the empty password it has."""
        self.ask(0, struct.pack("<HHHHI16sQ4H", 36, 4, 1, 0, 0, b"hearthglyph scan", 0, 0x0202, 0x0210, 0x0300, 0x0302))

        def setup(blob: bytes) -> tuple[int, bytes]:
            return self.ask(1, struct.pack("<HBBIIHHQ", 25, 0, 1, 0, 0, 88, len(blob), 0) + blob)
        status, body = setup(_WRAPPED)
        at = body.find(b"NTLMSSP\0\x02\0\0\0")
        if status != 0xC0000016 or at < 0 or len(body) < at + 48:
            return False
        said = body[at:]
        size, start = struct.unpack_from("<H", said, 40)[0], struct.unpack_from("<I", said, 44)[0]
        name = "Guest".encode("utf-16-le")
        empty = bytes.fromhex("31d6cfe0d16ae931b73c59d7e0c089c0")         # what an empty password always comes to
        key = hmac.new(empty, "GUEST".encode("utf-16-le"), hashlib.md5).digest()
        rest = b"\1\1" + bytes(14) + os.urandom(8) + bytes(4) + said[start:start + size] + bytes(4)
        answer = hmac.new(key, said[24:32] + rest, hashlib.md5).digest() + rest
        fields, data = b"", b""
        for part in (bytes(24), answer, b"", name, b"", b""):
            fields += struct.pack("<HHI", len(part), len(part), 72 + len(data))
            data += part
        third = b"NTLMSSP\0" + struct.pack("<I", 3) + fields + struct.pack("<I", 0xA2088201) + bytes.fromhex("0a0000000000000f") + data
        status, body = setup(_der(0xA1, _der(0x30, _der(0xA2, _der(0x04, third)))))
        return status == 0

    def share(self, name: str) -> bool:
        """Go to a share."""
        self.tree = 0
        path = f"\\\\{self.address}\\{name}".encode("utf-16-le")
        return self.ask(3, struct.pack("<HHHH", 9, 0, 72, len(path)) + path)[0] == 0

    def open(self, name: str, access: int, folder: bool = False) -> "bytes | None":
        """Open a file that's there, to read: its handle, or None if that isn't allowed."""
        path = name.encode("utf-16-le")
        status, body = self.ask(5, struct.pack("<HBBIQQIIIIIHHII", 57, 0, 0, 2, 0, 0, access, 0, 7, 1, 1 if folder else 0, 120, len(path), 0, 0)
                                + (path or b"\0"))
        return body[64:80] if status == 0 and len(body) >= 80 else None

    def names(self) -> list[str]:
        """The names of its shares, without the hidden ones."""
        pipe = self.open("srvsvc", 0x0012019F) if self.share("IPC$") else None
        if pipe is None:
            return []

        def call(data: bytes) -> bytes:
            status, body = self.ask(11, struct.pack("<HHI16sIIIIIIII", 57, 0, 0x0011C017, pipe, 120, len(data), 0, 0, 0, 4280, 1, 0) + data)
            if status not in (0, 0x80000005) or len(body) < 40:
                return b""
            start, size = struct.unpack_from("<II", body, 32)
            return body[start - 64:start - 64 + size]

        def packet(kind: int, body: bytes) -> bytes:
            return struct.pack("<BBBBIHHI", 5, 0, kind, 3, 0x10, 16 + len(body), 0, 1) + body
        call(packet(11, struct.pack("<HHIB3xHBx", 4280, 4280, 0, 1, 0, 1) + bytes.fromhex(
            "c84f324b7016d30112785a47bf6ee18803000000" "045d888aeb1cc9119fe808002b10486002000000")))
        server = (f"\\\\{self.address}\0").encode("utf-16-le")
        n = len(server) // 2
        ask = struct.pack("<IIII", 0x20000, n, 0, n) + server + bytes(-len(server) % 4) + struct.pack("<IIIIIII", 1, 1, 0x20004, 0, 0, 0xFFFFFFFF, 0)
        return _share_names(call(packet(0, struct.pack("<IHH", len(ask), 0, 15) + ask))[24:])


def _share_names(data: bytes) -> list[str]:
    """The folders in a list of shares, as Windows writes it."""
    try:
        count = struct.unpack_from("<I", data, 12)[0]
        if not 0 < count <= 500:
            return []
        kinds = [struct.unpack_from("<I", data, 24 + 12 * i + 4)[0] for i in range(count)]
        at, texts = 24 + 12 * count, []
        for _ in range(2 * count):
            size = struct.unpack_from("<I", data, at + 8)[0]
            texts.append(data[at + 12:at + 12 + 2 * size].decode("utf-16-le", "replace").rstrip("\0"))
            at += 12 + 2 * size + (-2 * size % 4)
    except struct.error:
        return []
    return [name for name, kind in zip(texts[::2], kinds) if kind & 0xFFFF == 0 and not name.endswith("$")]


@check("files-guest", "File shares anyone can open", "high", service="smb", guest=True,
       why="Anyone on the network can read those files, and perhaps change them.",
       fix="Turn guest access off for the share, and give people their own logins. In Samba that's guest ok = no.")
def files_guest(visit: Visit) -> "str | tuple[str, str] | None":
    """Signs in as Guest with an empty password, asks which shares there are, and tries to open each folder. No file's name is
    read, and nothing is changed."""
    with visit.open() as line:
        files = _Files(line, visit.address)
        if not files.sign_in():
            return None
        names = files.names()[:6]
        ours = [n for n in names if files.share(n) and files.open("", 0x00100081, folder=True) is not None]
    if ours:
        return f"Without a login, anyone can open {_some(ours)}"
    return "note", "It lets a guest in, but not into any share that was found"


#: The checks in this file
CHECKS: list[Check] = [c for c in list(globals().values()) if isinstance(c, Check)]
